# Changelog

All notable changes to MountBridge are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

---

## [Unreleased]

---

## [1.6.0] — 2026-12-30

### Added
- **KDE Plasma integration.** Dolphin's context menu gains **Add to MountBridge…**
  for `smb://`, `sftp://` and `nfs://` folders. The file manager sidebar toggle is
  hidden on Plasma, where Dolphin lists mounted shares itself, and the Add/Edit
  dialog uses KWin's title bar.
- `mountbridge --add ADDRESS` opens the Add Mount dialog filled in from an address,
  in the running instance if there is one.
- **Settings: turn NFS, SMB and SSHFS on or off.** A type that is off is hidden from
  the sidebar, the Add dialog and Discover, and isn't scanned for or auto-mounted.
  Its saved mounts are kept, and shares that are mounted stay listed until unmounted.
- **Unmount NFS/SMB shares from the file manager** or with a plain `umount`, on any
  desktop. Mounts are registered with `uhelper=mountbridge`, which leads back to
  the root helper and its checks. Shares mounted before upgrading need remounting.

### Security
- **Passwords are never saved in plain text.** With no keyring running and
  `python3-keyrings.alt` installed, `python-keyring` silently wrote them, base64
  encoded, to `~/.local/share/python_keyring/keyring_pass.cfg`. Only Secret Service
  and KWallet are accepted now. Without one, MountBridge says so at startup (if a
  mount needs a password) and when saving, with steps to fix it.
- Passwords already in that file are moved into the keyring at startup and removed
  from it; other applications' entries are left alone.

### Changed
- Notifications carry the application's desktop entry, and windows its icon.
- Package: KWallet satisfies the keyring recommendation, so installing on Plasma
  doesn't pull in gnome-keyring.

### Fixed
- On Wayland without the AppIndicator library, closing the window or starting with
  `--hidden` left MountBridge running with no window and no tray icon.
- **Mount** and **Import** button labels were unreadable (white on white) with the
  Breeze and Adwaita themes.
- **MountBridge could start without a window** and stay running, invisible, if the file
  manager's bookmarks held a malformed or non-UTF-8 line, or a saved mount had an empty
  field. Both are handled now; any other start-up failure shows an error and exits.
- One unreadable entry in `mounts.json` no longer discards all the others. It is
  skipped with a warning, and a copy of the file is kept.
- If saving fails (disk full, read-only home), you're told and nothing changes. The
  list on screen could previously differ from the file.
- Output that isn't UTF-8 no longer makes a successful mount look failed.
- **Discover** could keep spinning forever after an unexpected error.
- The root helper reports system errors as a message, not a Python traceback.
- One mount that can't be checked no longer makes others look healthy.
- Other programs' bookmark lines are kept exactly, whatever characters they contain.
- An SMB share already configured with different capitalisation (`LANDrive` and
  `LANdrive`) was offered again as a new mount.
- A saved password that couldn't be deleted along with its mount is now reported.
- SSHFS mounts without a key file still try ssh-agent when no keyring is running, and
  guest SMB mounts no longer need a keyring.

---

## [1.5.0] — 2026-10-17

### Added
- **Dead-mount detection.** Mounted shares are probed (`stat` in a child
  process with a 3 s timeout, plus a TCP check of the server) after network
  changes, on resume from suspend (logind `PrepareForSleep`) and every 60 s. A
  share whose server is gone shows a red dot with **Reconnect** and **Detach**
  instead of a misleading green "mounted".
- **Automatic recovery** for auto-mount and the new *Roaming* mounts: the dead
  mount is force-detached and remounted as soon as its server is reachable
  again, including after hopping Wi-Fi networks. Password-auth SSHFS mounts
  (which `reconnect` can't revive) now come back this way too.
- **Roaming mode** per mount: NFS `softerr,timeo=50,retrans=2`, SMB
  `echo_interval=10`. On by default for new mounts on laptops (DMI chassis
  type, or a system battery when that's unknown); off on desktops, where a
  `hard` NFS mount rides out a brief outage without risking data. Existing
  mounts are not changed.
- Helper: `umount NAME --force` (`umount -f -l`) and `tidy`. Unmounting a
  share whose server has gone now offers a forced detach instead of hanging
  until the timeout. Older helpers are handled (falls back to `--lazy`).
- SSHFS: `ConnectTimeout=10`, so mounting on a network that can't reach the
  server fails quickly.

### Fixed
- **Open Folder** could freeze the window on a dead NFS mount (`realpath()`
  stat'ed the mount root); it now uses `readlink()`.
- An unexpected error during mount/unmount left the card stuck on "Working…".
- The GUI gave up (60 s) before the helper did (90 s), so a slow mount could be
  reported as failed while succeeding, without its `~/mnt` shortcut. The helper
  now stops at 45 s, and missing shortcuts are recreated for mounted shares.
- Cleanup of leftovers: empty `/mnt/mountbridge/<user>/<name>` directories are
  removed after unmount or a failed mount; `~/mnt` shortcuts are removed when a
  mount is deleted or moved, and stale ones are swept at startup; credential
  files left in `/run/mountbridge` by a killed helper are removed.

---

## [1.4.0] — 2026-10-02

### Added
- **Show in file manager sidebar.** A bookmark toggle on each mount adds or
  removes a GTK bookmark (`~/.config/gtk-3.0/bookmarks`) for its `~/mnt/<name>`
  path, so it appears in Thunar's side pane and in GTK file dialogs. NFS/SMB
  mountpoints under `/mnt/mountbridge/` are otherwise not listed there.
  Bookmarks follow renames and are removed when the mount is deleted; other
  entries in the file are preserved as-is.
- README: "Why not just use Thunar / GVfs?" section.

---

## [1.3.0] — 2026-10-01

### Added
- **Credentialed SMB share browsing.** "SMB shares on host" now takes a
  username, password and optional domain, so NAS boxes that refuse anonymous
  listing (e.g. QNAP) show their shares. Login and connection failures are
  reported (`Login failed`, `Host unreachable`, …) instead of "no shares".
- Broadcast hits get a **Browse Shares** button that switches to share listing
  for that host.
- Each discovered share shows the local path it would be mounted at, and
  shares that are already configured show **Added** instead of Add Mount.
- The Add dialog opened from discovery is pre-filled with the share name,
  proposed local path, and the credentials used for listing (the password
  is saved to the keyring as usual, never to mounts.json).

### Changed
- New mounts default to `~/mnt/<name>` instead of `~/.mounts/<name>`.
  Existing mounts keep the paths stored in their config.

---

## [1.2.0] — 2026-09-24

### Security
- **Replaced the sudoers rule.** The 1.1 rule granted `mount`/`umount` with
  wildcard arguments, which let any process running as the user gain root
  (e.g. `sudo mount -t nfs --bind /tmp/x /etc`) and unmount arbitrary paths.
  NFS/SMB now go through `mountbridge-helper`, which allow-lists filesystem
  types and options, always adds `nosuid,nodev`, mounts only in a root-owned
  tree (`/mnt/mountbridge/<user>/`) and is the only command the new rule allows.
  `install.sh` detects and replaces the old rule.
- SSHFS passwords are passed with `-o password_stdin` instead of `sshpass -p`.
  sshpass overwrites its argv shortly after starting, so exposure was a brief
  race window, but it is now gone entirely; `sshpass` is no longer a dependency.
- SMB credentials are passed to the helper on stdin and written to a root-only
  file in `/run/mountbridge`; previously a user file was created world-readable
  and then `chmod`ed.
- Discovered hostnames are validated before use; `smbclient` credentials use
  an auth file instead of `-U user%pass`.
- `install.sh` no longer enables `user_allow_other` or adds the user to the
  obsolete `fuse` group.

### Fixed
- `pip install .` failed: invalid build backend `setuptools.backends.legacy`.
- UI could freeze on a hung NFS server: mount status called `realpath()` (stat)
  on every mountpoint in the system from the GTK main thread. Status now comes
  from `/proc/self/mountinfo` string comparison only.
- Mounts whose path contained a space never showed as mounted; `\134` escapes
  weren't decoded.
- The list was rebuilt every 12 s, resetting scroll position and dropping the
  "Working…" state mid-operation (allowing double mounts). Cards now update in
  place, driven by GIO's mount monitor; rebuilds happen only when needed.
- Closing the window quit the app (so the tray did nothing); tray icon objects
  could be garbage-collected.
- A corrupt `mounts.json` was silently replaced by an empty config on the next
  save. Writes are now atomic, and unreadable files are kept as
  `mounts.json.bad-<timestamp>`.
- Generated mount paths from display names could contain `/` or be absolute
  (`nas — /export` → `~/.mounts/nas__/export`); names are now slugified.
- `smbclient -L` could block on a password prompt; now uses `-N`/`-A` and
  grepable output (share names with spaces work).
- A locked keyring silently mounted SMB as guest; it now reports the error.
- Add/Edit dialog discarded invalid input on Save; it now validates in place.
- Removing a mounted entry deleted it even if unmount failed.
- "Open Folder" on an unreachable mount failed silently (the file manager's
  error was discarded); it now reports e.g. "Connection refused".
- A failure to save a password to the keyring was only printed to stderr; it
  is now shown in a dialog.
- `mountbridge --version`, referenced by the bug report template, didn't exist.
- Re-running `install.sh` failed with pipx's uv backend (`--force` can't
  replace an existing venv); it now uninstalls the old copy first.
- CI failed on its own lint config; `py.typed` was missing; `.[dev]` extra was
  undefined; sidebar layout gap; `Gdk` imported without a version.

### Added
- **Debian package** (`make deb`; built and install-tested in CI on Debian
  12/13/testing and Ubuntu 22.04/24.04). Installs the helper to
  `/usr/libexec/mountbridge/` and grants it to the `mountbridge` group.
- The installing user is asked (debconf) whether to get NFS/SMB access;
  unattended installs add nobody. `dpkg-reconfigure mountbridge` asks again.
- In the app, an NFS/SMB mount without access offers **Grant Access…**, which
  adds the user to the group via `pkexec` (administrator password).
- `mountbridge --help`; `--version`/`--help` work without a display.

### Changed
- NFS/SMB access is granted per **group** (`mountbridge`) instead of a sudoers
  rule naming one user, for both the package and `install.sh`. Users outside
  the group are told exactly what to ask their administrator.
- NFS default options are now `rw,hard` (was `rw,soft,timeo=30`, which risks
  silent data loss on writes; see nfs(5)).
- Busy unmounts offer a lazy unmount.
- Edit is disabled while a mount is active.
- Autostart launches minimised to the tray (`mountbridge --hidden`).
- Auto-mount waits for the network and reports failures.
- Installed with `pipx --system-site-packages` instead of
  `pip --break-system-packages`.
- Added a pytest suite (parsers, ops, store, root helper) and CI runs it on
  Python 3.11–3.14 along with shellcheck and a package build.
- Removed redundant `bin/mountbridge`.
- The version is defined once, in `pyproject.toml`; the app reads it from the
  installed package metadata and shows it in the window.

---

## [1.1.0] — 2026-03-16

### Added
- **Live mount detection** — scans `/proc/mounts` on startup and every 12 s;
  unmanaged NFS, SMB/CIFS and SSHFS mounts appear in a separate "Unmanaged Live
  Mounts" section with amber highlight border and LIVE badge
- **Import to Config** — pre-fills the add dialog from a live unmanaged mount
  (host, remote path, local path, username, port all populated automatically)
- **Unmount unmanaged** — unmount a live mount directly without importing it
- **Section divider rows** — visual separator between managed and unmanaged
  sections in the mount list
- **`LiveMountScanner`** class parsing nfs4, cifs and fuse.sshfs entries from
  `/proc/mounts` including kernel octal-escape decoding for paths with spaces
- Status bar now shows `• N unmanaged` when unmanaged mounts are present
- Sidebar type-filter badges count unmanaged mounts alongside managed ones
- Modular package structure: `constants`, `models`, `store`, `ops`, `discovery`,
  `widgets`, `window` modules

### Fixed
- **Window decorations missing on XFCE** — replaced `Gtk.HeaderBar` +
  `set_titlebar()` (GTK CSD) with a plain toolbar `Gtk.Box`; xfwm4 now renders
  the native title bar with min/max/close buttons correctly
- **`AttributeError: 'MainWindow' has no attribute 'lb'`** on startup —
  `select_row()` was called inside `_build_sidebar()` before `self.lb` was
  created; moved to end of `_build()` with a `hasattr` guard
- `CssProvider.load_from_data()` now receives bytes (`CSS.encode("utf-8")`)
  instead of a plain string

---

## [1.0.0] — 2024-10-xx

### Added
- Initial release
- Native GTK3 UI with XFCE-compatible styling
- NFS, SMB/CIFS and SSHFS mount management
- System keyring credential storage via `python3-keyring` / SecretService
- Network discovery: SMB broadcast (Avahi), SMB shares (`smbclient`),
  NFS exports (`showmount`)
- Per-mount auto-mount on login
- Ayatana AppIndicator3 system tray with Open/Quit menu
- libnotify desktop notifications on mount/unmount
- Sidebar navigation with per-type filters and count badges
- Search bar
- Ctrl+N keyboard shortcut to add a mount
- `install.sh` with interactive sudoers and FUSE configuration

[Unreleased]: https://github.com/mpx14/mountbridge/compare/v1.6.0...HEAD
[1.6.0]: https://github.com/mpx14/mountbridge/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/mpx14/mountbridge/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/mpx14/mountbridge/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/mpx14/mountbridge/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/mpx14/mountbridge/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/mpx14/mountbridge/releases/tag/v1.1.0
