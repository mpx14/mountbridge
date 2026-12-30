"""GTK3 widget classes: dialogs, cards, discovery panel.

Cards are views only: they render state and forward clicks to callbacks.
MainWindow owns all mount operations and threads.
"""
import os
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk, Pango

from .constants import MOUNTS_DIR, SYS_MOUNT_BASE
from .desktop import is_kde
from .discovery import Discovery
from .models import LiveMount, MountConfig, MountType
from .ops import default_roaming
from .parsing import slugify, valid_host
from .settings import ALL_TYPES, Settings

TYPE_LABELS = {"nfs": "NFS", "smb": "SMB / CIFS", "sshfs": "SSHFS"}


def _css(widget, *classes):
    ctx = widget.get_style_context()
    for c in classes:
        ctx.add_class(c)
    return widget


# ── Add / Edit mount dialog ──────────────────────────────────────────────────

class MountDialog(Gtk.Dialog):
    def __init__(self, parent, mount: Optional[MountConfig] = None, prefill=None,
                 password: str = "", types=ALL_TYPES):
        # A GTK header bar replaces the window manager's title bar; Plasma's own fits better.
        super().__init__(transient_for=parent, modal=True, use_header_bar=not is_kde())
        self.set_title("Edit Mount" if mount else "Add Mount")
        self.set_default_size(500, -1)
        self.edit = mount
        self._types = types
        self._build(mount or prefill)
        if password and not mount:
            self.pass_e.set_text(password)  # carried over from discovery; saved to keyring

    def _build(self, m=None):
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        save = self.add_button("Save Mount", Gtk.ResponseType.OK)
        _css(save, "suggested-action")
        self.set_default_response(Gtk.ResponseType.OK)

        c = self.get_content_area()
        if is_kde():
            c = self._scrolled(c)  # the buttons are below the form: keep them on screen
        c.set_spacing(0)
        c.set_margin_start(22)
        c.set_margin_end(22)
        c.set_margin_top(10)
        c.set_margin_bottom(18)

        self.err_lbl = Gtk.Label(xalign=0, wrap=True)
        self.err_lbl.set_no_show_all(True)
        _css(self.err_lbl, "error")
        c.pack_start(self.err_lbl, False, False, 6)

        self._lbl(c, "TYPE")
        self.type_combo = Gtk.ComboBoxText()
        current = getattr(m, "mount_type", None)
        for t in ALL_TYPES:
            if t in self._types or t == current:  # editing keeps a turned-off type
                self.type_combo.append(t, TYPE_LABELS[t])
        if not (current and self.type_combo.set_active_id(current)):
            self.type_combo.set_active(0)
        self.type_combo.connect("changed", self._type_changed)
        c.pack_start(self.type_combo, False, False, 4)

        self._lbl(c, "DISPLAY NAME")
        self.name_e = self._entry(c, "e.g. Home NAS, Media Server", m, "name")

        self._lbl(c, "HOST")
        self.host_e = self._entry(c, "Hostname or IP address", m, "host")

        self._lbl(c, "REMOTE PATH / SHARE")
        self.remote_e = self._entry(c, "/export/path  or  sharename", m, "remote_path")

        self._lbl(c, "LOCAL PATH")
        lbox = Gtk.Box(spacing=5)
        c.pack_start(lbox, False, False, 4)
        self.local_e = _css(Gtk.Entry(), "mb-entry")
        self.local_e.set_placeholder_text(f"{MOUNTS_DIR}/<name>  (default)")
        self.local_e.set_hexpand(True)
        if m and getattr(m, "local_path", ""):
            self.local_e.set_text(m.local_path)
        lbox.pack_start(self.local_e, True, True, 0)
        bb = Gtk.Button(label="Browse…")
        bb.connect("clicked", self._browse_local)
        lbox.pack_start(bb, False, False, 0)
        self.local_hint = _css(Gtk.Label(xalign=0, wrap=True), "mb-unmanaged-note")
        c.pack_start(self.local_hint, False, False, 0)

        # Credentials (hidden for NFS)
        self.creds_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        c.pack_start(self.creds_box, False, False, 0)
        self._lbl(self.creds_box, "CREDENTIALS")
        grd = Gtk.Grid(column_spacing=8, row_spacing=6)
        self.creds_box.pack_start(grd, False, False, 4)

        self.user_e = _css(Gtk.Entry(), "mb-entry")
        self.user_e.set_placeholder_text("Username (blank = guest)")
        self.user_e.set_hexpand(True)
        if m and getattr(m, "username", None):
            self.user_e.set_text(m.username)
        grd.attach(self.user_e, 0, 0, 1, 1)

        self.pass_e = _css(Gtk.Entry(), "mb-entry")
        self.pass_e.set_placeholder_text(
            "Leave blank to keep saved password" if self.edit else "Password (stored in keyring)")
        self.pass_e.set_visibility(False)
        self.pass_e.set_hexpand(True)
        grd.attach(self.pass_e, 1, 0, 1, 1)

        self.clear_pw = Gtk.CheckButton(label="Forget saved password")
        self.clear_pw.set_no_show_all(not self.edit)
        grd.attach(self.clear_pw, 1, 1, 1, 1)

        # SSH options (SSHFS only)
        self.ssh_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        c.pack_start(self.ssh_box, False, False, 0)
        self._lbl(self.ssh_box, "SSH PORT")
        self.port_e = self._entry(self.ssh_box, "22", m, "port")
        self._lbl(self.ssh_box, "SSH PRIVATE KEY (RECOMMENDED)")
        kbox = Gtk.Box(spacing=5)
        self.ssh_box.pack_start(kbox, False, False, 4)
        self.key_e = _css(Gtk.Entry(), "mb-entry")
        self.key_e.set_placeholder_text("~/.ssh/id_ed25519  (blank = ssh-agent / password)")
        self.key_e.set_hexpand(True)
        if m and getattr(m, "ssh_key", None):
            self.key_e.set_text(m.ssh_key)
        kbox.pack_start(self.key_e, True, True, 0)
        kb = Gtk.Button(label="Browse…")
        kb.connect("clicked", self._browse_key)
        kbox.pack_start(kb, False, False, 0)

        # Windows domain (SMB only)
        self.domain_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        c.pack_start(self.domain_box, False, False, 0)
        self._lbl(self.domain_box, "WINDOWS DOMAIN (OPTIONAL)")
        self.domain_e = self._entry(self.domain_box, "WORKGROUP", m, "domain")

        self._lbl(c, "EXTRA MOUNT OPTIONS (OPTIONAL)")
        self.opts_e = self._entry(c, "Comma-separated, e.g. ro,noatime", m, "options")

        arow = Gtk.Box(spacing=12)
        arow.set_margin_top(12)
        c.pack_start(arow, False, False, 0)
        al = Gtk.Label(label="Auto-mount when MountBridge starts", xalign=0)
        al.set_hexpand(True)
        arow.pack_start(al, True, True, 0)
        self.auto_sw = Gtk.Switch()
        self.auto_sw.set_valign(Gtk.Align.CENTER)
        self.auto_sw.set_active(bool(getattr(m, "auto_mount", False)) if m else False)
        arow.pack_start(self.auto_sw, False, False, 0)

        rrow = Gtk.Box(spacing=12)
        rrow.set_margin_top(8)
        c.pack_start(rrow, False, False, 0)
        rl = Gtk.Label(label="Roaming: fail fast and reconnect after network changes",
                       xalign=0)
        rl.set_line_wrap(True)
        rl.set_hexpand(True)
        rl.set_tooltip_text(
            "For laptops that move between networks. If the server disappears, "
            "MountBridge detaches the mount and remounts it when the server is back.\n\n"
            "NFS uses softerr,timeo=50,retrans=2: programs get an error after ~10 s "
            "instead of hanging, but one that ignores write errors can lose data. "
            "SMB checks the server every 10 s.\n\n"
            "On by default for new mounts on laptops, off on desktops.")
        rrow.pack_start(rl, True, True, 0)
        self.roam_sw = Gtk.Switch()
        self.roam_sw.set_valign(Gtk.Align.CENTER)
        # Editing keeps the saved choice; new, discovered and imported mounts get
        # the machine's default (on for laptops).
        self.roam_sw.set_active(bool(getattr(m, "roaming", False)) if self.edit
                                else default_roaming())
        rrow.pack_start(self.roam_sw, False, False, 0)

        self.show_all()
        self._type_changed(self.type_combo)

    def _scrolled(self, area) -> Gtk.Box:
        """A form box inside area that scrolls once it's taller than the screen."""
        display = Gdk.Display.get_default()
        parent = self.get_transient_for()
        gdkwin = parent.get_window() if parent else None
        monitor = (display.get_monitor_at_window(gdkwin) if gdkwin
                   else display.get_monitor(0))
        height = monitor.get_workarea().height if monitor else 768
        self._scroll = Gtk.ScrolledWindow()
        self._scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroll.set_propagate_natural_height(True)
        self._scroll.set_max_content_height(max(300, height - 160))  # title bar, buttons, panel
        area.pack_start(self._scroll, True, True, 0)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._scroll.add(box)
        return box

    def _fit(self):
        """Resize to the fields now shown (a scrolled form doesn't push the window)."""
        if getattr(self, "_scroll", None):
            self.resize(max(500, self.get_size()[0]), self.get_preferred_height()[1])

    def _lbl(self, parent, text):
        parent.pack_start(_css(Gtk.Label(label=text, xalign=0), "mb-field-label"),
                          False, False, 0)

    def _entry(self, parent, placeholder, m, attr):
        e = _css(Gtk.Entry(), "mb-entry")
        e.set_placeholder_text(placeholder)
        e.set_activates_default(True)
        val = getattr(m, attr, None) if m else None
        if val not in (None, ""):
            e.set_text(str(val))
        parent.pack_start(e, False, False, 4)
        return e

    def _mtype(self) -> str:
        return self.type_combo.get_active_id() or "nfs"

    def _type_changed(self, _combo):
        t = self._mtype()
        self.creds_box.set_visible(t != "nfs")
        self.ssh_box.set_visible(t == "sshfs")
        self.domain_box.set_visible(t == "smb")
        self.remote_e.set_placeholder_text(
            {"nfs": "/exports/data", "smb": "sharename", "sshfs": "/home/user  or  /"}[t])
        if t == "sshfs":
            self.local_hint.set_text("SSHFS mounts directly at this path.")
        else:
            self.local_hint.set_text(
                f"Mounted at {SYS_MOUNT_BASE}/<name>; this path becomes a shortcut to it.")
        self._fit()

    def _browse_local(self, _):
        d = Gtk.FileChooserDialog(title="Choose Local Path", transient_for=self,
                                  action=Gtk.FileChooserAction.SELECT_FOLDER)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Select", Gtk.ResponseType.OK)
        MOUNTS_DIR.mkdir(exist_ok=True)
        d.set_current_folder(str(MOUNTS_DIR))
        if d.run() == Gtk.ResponseType.OK:
            self.local_e.set_text(d.get_filename())
        d.destroy()

    def _browse_key(self, _):
        d = Gtk.FileChooserDialog(title="Choose SSH Key", transient_for=self,
                                  action=Gtk.FileChooserAction.OPEN)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        d.set_current_folder(str(Path.home() / ".ssh"))
        if d.run() == Gtk.ResponseType.OK:
            self.key_e.set_text(d.get_filename())
        d.destroy()

    def validate(self) -> Optional[str]:
        """Return an error message, or None if the form is valid."""
        v = self.values()
        if not v["name"]:
            return "Enter a display name."
        if not valid_host(v["host"]):
            return "Enter a valid hostname or IP address (IPv6 in [brackets])."
        if v["mount_type"] == "nfs" and not v["remote_path"].startswith("/"):
            return "NFS export path must start with /."
        if v["mount_type"] == "smb" and not v["remote_path"].strip("/"):
            return "Enter the share name."
        lp = v["local_path"]
        if lp and not os.path.isabs(os.path.expanduser(lp)):
            return "Local path must be absolute (or start with ~)."
        ps = self.port_e.get_text().strip()
        if v["mount_type"] == "sshfs" and ps and not (ps.isdigit() and 0 < int(ps) < 65536):
            return "SSH port must be 1–65535."
        if any(ch.isspace() for ch in v["options"]):
            return "Mount options must be comma-separated without spaces."
        return None

    def show_error(self, msg: str):
        self.err_lbl.set_text(msg)
        self.err_lbl.show()

    def values(self) -> dict:
        t = self._mtype()
        ps = self.port_e.get_text().strip()
        creds = t != "nfs"
        return {
            "mount_type":     t,
            "name":           self.name_e.get_text().strip(),
            "host":           self.host_e.get_text().strip(),
            "remote_path":    self.remote_e.get_text().strip(),
            "local_path":     self.local_e.get_text().strip(),
            "username":       (self.user_e.get_text().strip() or None) if creds else None,
            "password":       self.pass_e.get_text() if creds else "",
            "clear_password": self.clear_pw.get_active(),
            "ssh_key":        (self.key_e.get_text().strip() or None) if t == "sshfs" else None,
            "domain":         (self.domain_e.get_text().strip() or None) if t == "smb" else None,
            "port":           int(ps) if t == "sshfs" and ps.isdigit() else None,
            "options":        self.opts_e.get_text().strip(),
            "auto_mount":     self.auto_sw.get_active(),
            "roaming":        self.roam_sw.get_active(),
        }


# ── Managed mount card ───────────────────────────────────────────────────────

class MountCard(Gtk.ListBoxRow):
    def __init__(self, mount: MountConfig, on_toggle: Callable, on_open: Callable,
                 on_edit: Callable, on_delete: Callable,
                 on_bookmark: Optional[Callable] = None, bookmarked: bool = False,
                 on_detach: Optional[Callable] = None):
        super().__init__()
        self.mount = mount
        self._on_bookmark = on_bookmark
        self._on_detach = on_detach
        _css(self, "mb-card")
        self._build(on_toggle, on_open, on_edit, on_delete)
        self.set_bookmarked(bookmarked)

    def _build(self, on_toggle, on_open, on_edit, on_delete):
        m = self.mount
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        for side in ("start", "end", "top", "bottom"):
            getattr(outer, f"set_margin_{side}")(14 if side in ("start", "end") else 12)
        self.add(outer)

        top = Gtk.Box(spacing=8)
        top.set_valign(Gtk.Align.CENTER)
        outer.pack_start(top, False, False, 0)
        top.pack_start(_css(Gtk.Label(label=m.mount_type.upper()), "mb-type",
                            f"mb-type-{m.mount_type}"), False, False, 0)

        name_lbl = _css(Gtk.Label(label=m.name, xalign=0), "mb-name")
        name_lbl.set_hexpand(True)
        name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        top.pack_start(name_lbl, True, True, 0)

        self.dot = _css(Gtk.Box(), "mb-dot", "mb-dot-off")
        top.pack_start(self.dot, False, False, 0)

        if m.mount_type == MountType.SMB:
            remote = f"\\\\{m.host}\\{m.remote_path}"
        elif m.mount_type == MountType.NFS:
            remote = f"{m.host}:{m.remote_path}"
        else:
            remote = f"{m.username + '@' if m.username else ''}{m.host}:{m.remote_path}"
        path_lbl = _css(Gtk.Label(label=f"{remote}  →  {m.local_path}", xalign=0), "mb-remote")
        path_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        path_lbl.set_margin_top(4)
        outer.pack_start(path_lbl, False, False, 0)

        flags = [f for f, on in (("⟳ auto-mount", m.auto_mount),
                                 ("⇄ roaming", getattr(m, "roaming", False))) if on]
        if flags:
            al = Gtk.Label(label="   ".join(flags), xalign=0)
            al.set_opacity(0.45)
            al.set_margin_top(2)
            outer.pack_start(al, False, False, 0)

        acts = Gtk.Box(spacing=6)
        acts.set_margin_top(10)
        outer.pack_start(acts, False, False, 0)

        self.mount_btn = _css(Gtk.Button(label="Mount"), "mb-btn", "mb-btn-mount")
        self.mount_btn.connect("clicked", lambda _: on_toggle(m))
        acts.pack_start(self.mount_btn, False, False, 0)

        self.open_btn = _css(Gtk.Button(label="Open Folder"), "mb-btn", "mb-btn-secondary")
        self.open_btn.connect("clicked", lambda _: on_open(m))
        self.open_btn.set_sensitive(False)
        acts.pack_start(self.open_btn, False, False, 0)

        # Shown only while the mount is dead: force-detach without remounting.
        self.detach_btn = _css(Gtk.Button(label="Detach"), "mb-btn", "mb-btn-unmount")
        self.detach_btn.set_tooltip_text("Force-detach without reconnecting. "
                                         "Changes not yet written to the server are lost.")
        self.detach_btn.set_no_show_all(True)
        if self._on_detach:
            self.detach_btn.connect("clicked", lambda _: self._on_detach(m))
        acts.pack_start(self.detach_btn, False, False, 0)

        spacer = Gtk.Label()
        spacer.set_hexpand(True)
        acts.pack_start(spacer, True, True, 0)

        self.bm_btn = Gtk.ToggleButton()
        self.bm_btn.set_image(Gtk.Image.new_from_icon_name("user-bookmarks-symbolic",
                                                           Gtk.IconSize.SMALL_TOOLBAR))
        self._bm_handler = self.bm_btn.connect("toggled", self._bm_toggled)
        self.bm_btn.set_no_show_all(self._on_bookmark is None)
        acts.pack_start(self.bm_btn, False, False, 0)

        for icon, tip, cb in (("document-edit-symbolic", "Edit", on_edit),
                              ("user-trash-symbolic", "Remove", on_delete)):
            b = Gtk.Button()
            b.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.SMALL_TOOLBAR))
            b.set_tooltip_text(tip)
            b.connect("clicked", lambda _, cb=cb: cb(m))
            acts.pack_start(b, False, False, 0)

        self.show_all()

    def _bm_toggled(self, btn):
        if self._on_bookmark:
            self._on_bookmark(self.mount, btn.get_active())

    def set_bookmarked(self, on: bool):
        """Reflect bookmark state without re-triggering the callback."""
        with self.bm_btn.handler_block(self._bm_handler):
            self.bm_btn.set_active(on)
        self.bm_btn.set_tooltip_text("Remove from file manager sidebar" if on
                                     else "Show in file manager sidebar")

    def update(self, mounted: bool, busy: bool, dead: bool = False):
        """dead: listed in the mount table, but the server isn't answering."""
        dead = dead and mounted
        ctx = self.dot.get_style_context()
        for c in ("mb-dot-on", "mb-dot-off", "mb-dot-busy", "mb-dot-err"):
            ctx.remove_class(c)
        ctx.add_class("mb-dot-busy" if busy else "mb-dot-err" if dead
                      else ("mb-dot-on" if mounted else "mb-dot-off"))
        self.dot.set_tooltip_text("Mounted, but the server is not responding" if dead
                                  else None)

        self.open_btn.set_sensitive(mounted and not busy and not dead)
        self.mount_btn.set_sensitive(not busy)
        self.detach_btn.set_visible(dead and not busy and self._on_detach is not None)
        bctx = self.mount_btn.get_style_context()
        self.mount_btn.set_tooltip_text(None)
        if busy:
            self.mount_btn.set_label("Working…")
        elif dead:
            self.mount_btn.set_label("Reconnect")
            self.mount_btn.set_tooltip_text("Detach the dead mount and mount it again "
                                            "once the server is reachable")
            bctx.remove_class("mb-btn-unmount")
            bctx.add_class("mb-btn-mount")
        elif mounted:
            self.mount_btn.set_label("Unmount")
            bctx.remove_class("mb-btn-mount")
            bctx.add_class("mb-btn-unmount")
        else:
            self.mount_btn.set_label("Mount")
            bctx.remove_class("mb-btn-unmount")
            bctx.add_class("mb-btn-mount")


# ── Section divider ──────────────────────────────────────────────────────────

class SectionRow(Gtk.ListBoxRow):
    """Non-interactive label row separating managed and unmanaged sections."""

    def __init__(self, text: str):
        super().__init__()
        self.set_selectable(False)
        self.set_activatable(False)
        self.add(_css(Gtk.Label(label=text, xalign=0), "mb-section-divider"))
        self.show_all()


# ── Unmanaged mount card ─────────────────────────────────────────────────────

class UnmanagedMountCard(Gtk.ListBoxRow):
    """Card for a live network mount not tracked in the MountBridge config."""

    def __init__(self, lm: LiveMount, on_import: Callable, on_open: Callable,
                 on_unmount: Callable):
        super().__init__()
        self.lm = lm
        _css(self, "mb-card-unmanaged")
        self._build(on_import, on_open, on_unmount)

    def _build(self, on_import, on_open, on_unmount):
        lm = self.lm
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        for side in ("start", "end", "top", "bottom"):
            getattr(outer, f"set_margin_{side}")(14 if side in ("start", "end") else 12)
        self.add(outer)

        top = Gtk.Box(spacing=8)
        top.set_valign(Gtk.Align.CENTER)
        outer.pack_start(top, False, False, 0)
        top.pack_start(_css(Gtk.Label(label=lm.mount_type.upper()), "mb-type",
                            f"mb-type-{lm.mount_type}"), False, False, 0)
        top.pack_start(_css(Gtk.Label(label="LIVE"), "mb-type", "mb-type-live"),
                       False, False, 0)
        name_lbl = _css(Gtk.Label(label=f"{lm.host} — {lm.remote_path}", xalign=0), "mb-name")
        name_lbl.set_hexpand(True)
        name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        top.pack_start(name_lbl, True, True, 0)
        top.pack_start(_css(Gtk.Box(), "mb-dot", "mb-dot-on"), False, False, 0)

        path_lbl = _css(Gtk.Label(label=f"{lm.device}  →  {lm.local_path}", xalign=0),
                        "mb-remote")
        path_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        path_lbl.set_margin_top(4)
        outer.pack_start(path_lbl, False, False, 0)
        outer.pack_start(_css(Gtk.Label(
            label="Not managed by MountBridge — import to track, edit and auto-mount it.",
            xalign=0), "mb-unmanaged-note"), False, False, 0)

        acts = Gtk.Box(spacing=6)
        acts.set_margin_top(10)
        outer.pack_start(acts, False, False, 0)

        imp = _css(Gtk.Button(label="Import to Config"), "mb-btn", "mb-btn-mount")
        imp.connect("clicked", lambda _: on_import(lm))
        acts.pack_start(imp, False, False, 0)
        opn = _css(Gtk.Button(label="Open Folder"), "mb-btn", "mb-btn-secondary")
        opn.connect("clicked", lambda _: on_open(lm.local_path))
        acts.pack_start(opn, False, False, 0)
        spacer = Gtk.Label()
        spacer.set_hexpand(True)
        acts.pack_start(spacer, True, True, 0)
        self.unmount_btn = _css(Gtk.Button(label="Unmount"), "mb-btn", "mb-btn-unmount")
        self.unmount_btn.connect("clicked", lambda _: on_unmount(self))
        acts.pack_start(self.unmount_btn, False, False, 0)
        self.show_all()

    def set_busy(self, busy: bool):
        self.unmount_btn.set_label("Working…" if busy else "Unmount")
        self.unmount_btn.set_sensitive(not busy)


# ── Network discovery panel ──────────────────────────────────────────────────

class DiscoveryPanel(Gtk.Box):
    """Scan the network and offer each share/export as a ready-to-add mount.

    on_add(host, path, mtype, creds) opens the add dialog; creds is a dict with
    username/password/domain used for the SMB listing, so they needn't be retyped.
    propose(host, path, mtype) -> (local_path, existing_name|None) previews where
    a new mount would go and flags shares that are already configured.
    """

    MODE_BROADCAST, MODE_SMB, MODE_NFS = "broadcast", "smb", "nfs"
    # (mode, label, mount type it belongs to). SSHFS has nothing to discover.
    MODES = ((MODE_BROADCAST, "SMB broadcast", "smb"),
             (MODE_SMB, "SMB shares on host", "smb"),
             (MODE_NFS, "NFS exports on host", "nfs"))

    def __init__(self, disc: Discovery, on_add: Callable, propose: Callable):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.disc = disc
        self.on_add = on_add
        self.propose = propose
        self._creds = {"username": None, "password": "", "domain": None}
        self._build()

    def _build(self):
        tb = Gtk.Box(spacing=8)
        tb.set_margin_start(12)
        tb.set_margin_end(12)
        tb.set_margin_top(14)
        tb.set_margin_bottom(6)
        self.pack_start(tb, False, False, 0)

        self.mode_combo = Gtk.ComboBoxText()
        for mode, label, _type in self.MODES:
            self.mode_combo.append(mode, label)
        self.mode_combo.set_active_id(self.MODE_BROADCAST)
        self.mode_combo.connect("changed", self._mode_changed)
        tb.pack_start(self.mode_combo, False, False, 0)

        self.host_e = Gtk.Entry()
        self.host_e.set_placeholder_text("Target host (for SMB shares / NFS)")
        self.host_e.set_hexpand(True)
        self.host_e.set_no_show_all(True)
        self.host_e.connect("activate", self._scan)
        tb.pack_start(self.host_e, True, True, 0)

        self.scan_btn = _css(Gtk.Button(label="Scan Network"), "suggested-action")
        self.scan_btn.connect("clicked", self._scan)
        tb.pack_start(self.scan_btn, False, False, 0)

        self.spinner = Gtk.Spinner()
        tb.pack_start(self.spinner, False, False, 0)

        # Credentials for listing SMB shares (most NAS boxes refuse anonymous listing).
        self.creds_row = Gtk.Box(spacing=8)
        self.creds_row.set_margin_start(12)
        self.creds_row.set_margin_end(12)
        self.creds_row.set_margin_bottom(10)
        self.creds_row.set_no_show_all(True)
        self.pack_start(self.creds_row, False, False, 0)
        self.user_e = Gtk.Entry()
        self.user_e.set_placeholder_text("Username (blank = anonymous)")
        self.user_e.set_hexpand(True)
        self.pass_e = Gtk.Entry()
        self.pass_e.set_placeholder_text("Password")
        self.pass_e.set_visibility(False)
        self.pass_e.set_hexpand(True)
        self.domain_e = Gtk.Entry()
        self.domain_e.set_placeholder_text("Domain (optional)")
        self.domain_e.set_width_chars(14)
        for e in (self.user_e, self.pass_e, self.domain_e):
            e.connect("activate", self._scan)
            e.show()
            self.creds_row.pack_start(e, e is not self.domain_e, True, 0)

        self.pack_start(Gtk.Separator(), False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        self.pack_start(scroll, True, True, 0)
        self.lb = Gtk.ListBox()
        self.lb.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.add(self.lb)

        self._intro()
        self.show_all()

    def _intro(self):
        hint = "Use the scanner above to find shares on your network."
        if is_kde():
            hint += (" You can also browse to a share under Network in Dolphin, "
                     "right-click it and choose Add to MountBridge.")
        self._add_hint(hint)

    def set_types(self, enabled):
        """Offer only the scans for enabled mount types."""
        keep = self.mode_combo.get_active_id()
        self.mode_combo.remove_all()
        for mode, label, mtype in self.MODES:
            if mtype in enabled:
                self.mode_combo.append(mode, label)
        if not self.mode_combo.set_active_id(keep):
            self.mode_combo.set_active(0)
            self._clear()  # results of a scan type that's now off
            self._intro()

    def _mode_changed(self, combo):
        mode = combo.get_active_id()
        self.host_e.set_visible(mode in (self.MODE_SMB, self.MODE_NFS))
        self.creds_row.set_visible(mode == self.MODE_SMB)
        self.scan_btn.set_label("Scan Network" if mode == self.MODE_BROADCAST else "List")

    def _clear(self):
        for r in self.lb.get_children():
            self.lb.remove(r)

    def _add_hint(self, text):
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        lbl = Gtk.Label(label=text, xalign=0, wrap=True)
        lbl.set_opacity(0.45)
        lbl.set_margin_start(14)
        lbl.set_margin_top(16)
        row.add(lbl)
        self.lb.add(row)
        self.lb.show_all()

    def _busy(self, busy: bool):
        self.scan_btn.set_sensitive(not busy)
        (self.spinner.start if busy else self.spinner.stop)()

    def _scan(self, _):
        self._clear()
        mode = self.mode_combo.get_active_id()
        if not mode:
            return
        host = self.host_e.get_text().strip()
        if mode in (self.MODE_SMB, self.MODE_NFS) and not valid_host(host):
            self._add_hint("Enter a valid hostname or IP address first.")
            return
        self._busy(True)
        if mode == self.MODE_BROADCAST:
            self.disc.smb_broadcast(self._on_broadcast)
        elif mode == self.MODE_SMB:
            self._creds = {
                "username": self.user_e.get_text().strip() or None,
                "password": self.pass_e.get_text(),
                "domain":   self.domain_e.get_text().strip() or None,
            }
            self.disc.smb_shares(host, self._creds["username"] or "", self._creds["password"],
                                 self._on_smb_shares, domain=self._creds["domain"] or "")
        else:
            self.disc.nfs_exports(host, self._on_nfs_exports)

    def _browse_host(self, host):
        """From a broadcast hit, switch to share listing for that host."""
        self.host_e.set_text(host)
        self.mode_combo.set_active_id(self.MODE_SMB)
        self._clear()
        self._add_hint(f"Enter credentials for {host} (or leave blank for anonymous), "
                       "then press List.")
        (self.user_e if not self.user_e.get_text() else self.scan_btn).grab_focus()

    def _on_broadcast(self, results):
        self._busy(False)
        if not results:
            self._add_hint("No SMB hosts found via Avahi. Try specifying a host directly.")
            return
        for r in results:
            self._host_row(r["host"], r.get("detail", ""))
        self.lb.show_all()

    def _on_smb_shares(self, host, shares, error=None):
        self._busy(False)
        if not shares:
            if error:
                self._add_hint(f"{host}: {error}")
            elif not self._creds["username"]:
                self._add_hint(f"No shares listed anonymously on {host}. "
                               "Enter a username and password and try again.")
            else:
                self._add_hint(f"No shares found on {host}.")
            return
        for sh in shares:
            self._result_row(host, sh, "smb", f"\\\\{host}\\{sh}")
        self.lb.show_all()

    def _on_nfs_exports(self, host, exports):
        self._busy(False)
        if not exports:
            self._add_hint(f"No NFS exports found on {host}. "
                           "NFSv4-only servers don't answer showmount — add the mount manually.")
            return
        for p in exports:
            self._result_row(host, p, "nfs", f"{host}:{p}")
        self.lb.show_all()

    def _row_shell(self, host, detail, mtype):
        row = Gtk.ListBoxRow()
        box = _css(Gtk.Box(spacing=12), "mb-disc-row")
        row.add(box)
        icons = {"smb": "network-workgroup-symbolic", "nfs": "drive-harddisk-symbolic"}
        box.pack_start(Gtk.Image.new_from_icon_name(
            icons.get(mtype, "network-server-symbolic"), Gtk.IconSize.BUTTON), False, False, 0)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info.set_hexpand(True)
        box.pack_start(info, True, True, 0)
        info.pack_start(_css(Gtk.Label(label=host, xalign=0), "mb-disc-host"), False, False, 0)
        if detail:
            info.pack_start(_css(Gtk.Label(label=detail, xalign=0), "mb-disc-detail"),
                            False, False, 0)
        box.pack_start(_css(Gtk.Label(label=mtype.upper()), "mb-type", f"mb-type-{mtype}"),
                       False, False, 0)
        self.lb.add(row)
        return box

    def _host_row(self, host, detail):
        box = self._row_shell(host, detail, "smb")
        btn = Gtk.Button(label="Browse Shares")
        btn.connect("clicked", lambda _, h=host: self._browse_host(h))
        box.pack_start(btn, False, False, 0)

    def _result_row(self, host, path, mtype, detail):
        local, existing = self.propose(host, path, mtype)
        home = str(Path.home())
        shown = "~" + local[len(home):] if local.startswith(home + "/") else local
        box = self._row_shell(host, f"{detail}  →  {shown}" if not existing else detail, mtype)
        if existing:
            btn = Gtk.Button(label="Added")
            btn.set_sensitive(False)
            btn.set_tooltip_text(f"Already configured as \"{existing}\"")
        else:
            btn = Gtk.Button(label="Add Mount")
            btn.connect("clicked", lambda _, h=host, p=path, t=mtype:
                        self.on_add(h, p, t, dict(self._creds) if t == "smb" else {}))
        box.pack_start(btn, False, False, 0)


# ── Settings ─────────────────────────────────────────────────────────────────

class SettingsPanel(Gtk.Box):
    """One switch per mount type. on_change(type, on) saves and applies it."""

    HELP = {
        "nfs":   "NFS exports from a NAS or Linux server.",
        "smb":   "Windows and NAS shares. Discovery uses Avahi and smbclient.",
        "sshfs": "Folders on any machine you can reach over SSH.",
    }

    def __init__(self, settings: Settings, on_change: Callable):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.settings = settings
        self._on_change = on_change
        self._switches = {}
        for side in ("start", "end"):
            getattr(self, f"set_margin_{side}")(18)
        self.pack_start(_css(Gtk.Label(label="MOUNT TYPES", xalign=0), "mb-field-label"),
                        False, False, 0)
        intro = Gtk.Label(label="Types you turn off are hidden: no discovery, no auto-mount, "
                                "and not offered when adding a mount. Saved mounts are kept and "
                                "come back when you turn the type on. Anything mounted now stays "
                                "mounted and listed until you unmount it.", xalign=0, wrap=True)
        intro.set_opacity(0.7)
        self.pack_start(intro, False, False, 6)
        for t in ALL_TYPES:
            row = Gtk.Box(spacing=12)
            row.set_margin_top(12)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            text.set_hexpand(True)
            text.pack_start(_css(Gtk.Label(label=TYPE_LABELS[t], xalign=0), "mb-disc-host"),
                            False, False, 0)
            sub = Gtk.Label(label=self.HELP[t], xalign=0, wrap=True)
            sub.set_opacity(0.55)
            text.pack_start(sub, False, False, 0)
            row.pack_start(text, True, True, 0)
            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.get_accessible().set_name(TYPE_LABELS[t])
            handler = sw.connect("notify::active", self._toggled, t)
            row.pack_start(sw, False, False, 0)
            self._switches[t] = (sw, handler)
            self.pack_start(row, False, False, 0)
        self.sync()
        self.show_all()

    def _toggled(self, sw, _param, mtype):
        self._on_change(mtype, sw.get_active())

    def sync(self):
        """Show the saved state. The last type that's on can't be turned off."""
        for t, (sw, handler) in self._switches.items():
            on = t in self.settings.enabled
            with sw.handler_block(handler):
                sw.set_active(on)
            last = on and len(self.settings.enabled) == 1
            sw.set_sensitive(not last)
            sw.set_tooltip_text("At least one mount type must stay on" if last else None)


def default_local_path(name: str, taken: set) -> str:
    """~/mnt/<slug>, suffixed -2, -3… if another mount already uses it."""
    base = slugify(name)
    candidate, n = base, 2
    while str(MOUNTS_DIR / candidate) in taken:
        candidate, n = f"{base}-{n}", n + 1
    return str(MOUNTS_DIR / candidate)
