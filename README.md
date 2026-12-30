# MountBridge

> A network mount manager for **XFCE / Debian** — NFS, SMB/CIFS and SSHFS with system keyring credential storage, live mount discovery and a clean native GTK3 UI.

![License](https://img.shields.io/badge/license-GPLv3-blue)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![GTK](https://img.shields.io/badge/GTK-3.0-green)
![Platform](https://img.shields.io/badge/platform-Debian%20%2F%20XFCE-orange)

![MountBridge main window with NFS, SMB and SSHFS mounts](docs/screenshot.png)

---

## Features

| Feature | Detail |
|---|---|
| **Mount types** | NFS, SMB/CIFS, SSHFS |
| **Credentials** | Stored in the system keyring (gnome-keyring / KWallet via SecretService — never written to disk in plaintext) |
| **Live mount detection** | Watches the kernel mount table (`/proc/self/mountinfo`) and updates instantly — unmanaged NFS/SMB/SSHFS mounts appear automatically with an **Import** button. Never stats a mountpoint, so a hung server can't freeze the UI |
| **Network discovery** | SMB broadcast via Avahi mDNS · SMB share listing via `smbclient` · NFS export listing via `showmount` |
| **Mount types on/off** | **Settings** turns NFS, SMB and SSHFS on or off. A type that is off is hidden, never scanned for and never auto-mounted; its saved mounts are kept |
| **Auto-mount** | Per-mount toggle; runs when MountBridge starts, waiting for the network if needed |
| **Dead-mount recovery** | After a network change, resume from suspend, or every 60 s, mounted shares are probed from a separate process (a hung server can't freeze MountBridge). A share whose server has gone shows a red dot with **Reconnect** and **Detach**; *Roaming* and auto-mount shares are detached and remounted automatically once the server is reachable again |
| **Roaming mode** | Per-mount toggle for laptops (on by default for new mounts when MountBridge runs on one): NFS uses `softerr,timeo=50,retrans=2` so programs get an error instead of hanging, SMB checks the server every 10 s |
| **XFCE native** | Uses xfwm4 server-side decorations (no GTK CSD) — title bar, min/max/close behave normally |
| **System tray** | Ayatana AppIndicator3 with Open/Quit menu; falls back to `Gtk.StatusIcon`. Closing the window keeps MountBridge running in the tray |
| **File manager integration** | **Open Folder** opens a mount in Thunar (or your default file manager); the bookmark toggle adds it to the file manager's side pane |
| **KDE Plasma** | Uses what Plasma already provides — see [KDE Plasma](#kde-plasma) |
| **Notifications** | libnotify desktop notification on mount/unmount success or failure |
| **Keyboard shortcuts** | Ctrl+N — add a mount · Ctrl+Q — quit |
| **Least privilege** | NFS/SMB go through a small validating root helper; SSHFS never uses root |

---

## Why not just use Thunar / GVfs?

If you only open a share now and then, Thunar's `smb://` / `sftp://` locations
are fine and you don't need MountBridge. The difference is what kind of mount
you get:

| | Thunar / GVfs | MountBridge |
|---|---|---|
| **Mount** | GVfs userspace daemon | Kernel NFS / CIFS mount (SSHFS via FUSE) |
| **Path** | Auto-generated, e.g. `/run/user/1000/gvfs/smb-share:server=nas,share=media` | `~/mnt/<name>` |
| **Apps that don't use GIO** (shell, rsync, Wine, media players, IDEs) | Go through GVfs's FUSE bridge — typically slower, with weaker locking and `mmap` behaviour | See an ordinary directory |
| **NFS** | Userspace `libnfs` backend | Kernel NFS client |
| **Mount options** | None exposed | Allow-listed NFS/CIFS options (`vers`, `sec`, `rsize`/`wsize`, `nconnect`, `cache`, `file_mode`, …) |
| **Mount at login** | No | Per-mount auto-mount |
| **Other protocols** | FTP, WebDAV, MTP, AFP, … | Not in scope |

The two work together rather than compete: **Open Folder** opens a mount in
Thunar, and the bookmark toggle on each mount adds it to Thunar's side pane.
That matters for NFS/SMB, whose real mountpoints live under
`/mnt/mountbridge/` and don't appear there on their own.

---

## KDE Plasma

MountBridge detects Plasma and leaves to it what it already does:

| Job | Handled by |
|---|---|
| Showing mounts in the file manager | Dolphin lists mounted shares by itself, under **Remote** (older versions put SSHFS under **Devices**), so the sidebar toggle is hidden |
| Unmounting from the file manager | Dolphin's own unmount/eject on that entry; NFS and SMB shares are passed to the MountBridge helper (this works for a plain `umount` on any desktop) |
| Finding shares | Browse **Network** in Dolphin, right-click a share and choose **Add to MountBridge…** The built-in Discover page still works |
| Passwords | KWallet should be picked up through the `keyring` library, but this is **not verified yet** |
| Window title bars | KWin, including for the Add/Edit dialog |

The menu entry runs `mountbridge --add ADDRESS`, which also works from a terminal or
script with `smb://`, `sftp://` and `nfs://` addresses.

Passwords saved in gnome-keyring aren't copied to KWallet.

---

## Requirements

### Debian / Ubuntu packages

```bash
sudo apt install \
    python3-gi python3-gi-cairo gir1.2-gtk-3.0 \
    gir1.2-notify-0.7 \
    python3-keyring python3-secretstorage \
    sshfs cifs-utils nfs-common \
    avahi-utils smbclient pipx \
    gnome-keyring
```

### Optional (system tray icon)

```bash
# Prefer Ayatana (modern):
sudo apt install gir1.2-ayatanaappindicator3-0.1
# Or legacy:
sudo apt install gir1.2-appindicator3-0.1
```

---

## Installation

### Debian package (recommended)

One `.deb` works on **Debian 12, 13 and testing**, **Ubuntu 22.04 and 24.04**,
and distributions based on them (Linux Mint, Pop!_OS, …). Download
`mountbridge_<version>_all.deb` from the
[Releases](https://github.com/mpx14/mountbridge/releases) page, then:

```bash
sudo apt install ./mountbridge_1.5.0_all.deb
```

`apt` pulls in all dependencies. The package installs the app, the NFS/SMB root
helper and a sudoers rule for the `mountbridge` group, and asks whether **you**
(the user running `sudo apt install`) should get NFS/SMB access. Answer yes, then
log out and back in once. SSHFS works for everyone without any of this.

Other ways to grant NFS/SMB access — for other users on a shared machine, or if
you answered no:

- **In MountBridge:** mounting an NFS/SMB share without access offers
  **Grant Access…**, which asks for an administrator's password.
- `sudo dpkg-reconfigure mountbridge` asks the question again for you.
- `sudo adduser <user> mountbridge` for any user.

Each takes effect at that user's next login. Unattended installs
(`DEBIAN_FRONTEND=noninteractive`) never add anyone.

**Switching from `install.sh` to the package:**

```bash
pipx uninstall mountbridge            # or ~/.local/bin/mountbridge shadows /usr/bin/mountbridge
rm -f ~/.local/share/applications/mountbridge.desktop \
      ~/.local/share/icons/hicolor/scalable/apps/mountbridge.svg
sudo rm -f /usr/local/libexec/mountbridge-helper
sed -i 's|^Exec=.*|Exec=mountbridge --hidden|' ~/.config/autostart/mountbridge.desktop  # if you use autostart
sudo apt install ./mountbridge_1.5.0_all.deb
```

The package replaces the sudoers rule written by `install.sh` (or by 1.1)
automatically, without a configuration-file prompt.

### Build the package yourself

```bash
git clone https://github.com/mpx14/mountbridge.git
cd mountbridge
sudo apt-get build-dep ./      # debhelper, dh-python, pybuild-plugin-pyproject, …
make deb                       # → dist/mountbridge_<version>_all.deb
```

Build on the **oldest** release you want to support (the CI builds on Debian 12);
the result installs on newer ones.

### From source (`install.sh`)

For distributions without a package, or to run the latest `main`:

```bash
git clone https://github.com/mpx14/mountbridge.git
cd mountbridge
bash install.sh
```

The installer will:

1. Install the `apt` dependencies
2. Install the `mountbridge` Python package with `pipx` (its venv can see apt's `python3-gi`)
3. Create `~/mnt/` and `~/.config/mountbridge/`
4. Install the `.desktop` entry and SVG icon
5. Optionally create an autostart entry (starts minimised to the tray)
6. Optionally install the NFS/SMB root helper and sudoers rule, create the
   `mountbridge` group and add you to it (and replace the unsafe rule from 1.1)

---

## NFS / SMB and root

SSHFS is fully userspace — no root is ever involved. Mounting NFS and SMB/CIFS
requires root, so MountBridge uses a small root helper and a sudoers rule that
lets members of the `mountbridge` group run **only that helper**:

```
%mountbridge ALL=(root) NOPASSWD: /usr/libexec/mountbridge/mountbridge-helper
```

(With `install.sh` the helper lives at `/usr/local/libexec/mountbridge-helper`
instead.) Grant a user access with `sudo adduser <user> mountbridge`; it takes
effect at their next login. MountBridge tells users who aren't in the group yet
exactly what to ask their administrator.

The helper is the security boundary. It:

- mounts only `nfs`, `nfs4` and `cifs`, only at `/mnt/mountbridge/<user>/<name>`
  (a root-owned tree the user can't tamper with);
- accepts only allow-listed mount options, and always adds `nosuid,nodev`;
- forces `uid`/`gid` on CIFS mounts to the calling user;
- reads SMB credentials from stdin and never from the command line;
- unmounts only nfs/cifs mounts in the caller's own directory (`--force`,
  i.e. `umount -f -l`, detaches one whose server has gone);
- registers each mount with `uhelper=mountbridge`, so your own `umount` (or a file
  manager's eject button) reaches the helper through `/usr/sbin/umount.mountbridge`,
  a small script with no privileges of its own;
- removes a mountpoint directory once it's unmounted, and `tidy` (run at
  startup) removes empty, unused ones left by older versions.

`~/mnt/<name>` is created as a shortcut (symlink) to the real mountpoint.
Mounts created before 1.3 keep their existing `~/.mounts/<name>` paths.

> **Upgrading from 1.1:** the old rule granted `mount`/`umount` with wildcard
> arguments, which is equivalent to full root (for example `mount --bind` over
> `/etc`). Both the package and `install.sh` detect and replace it. If you're
> not upgrading right away, remove it now: `sudo rm /etc/sudoers.d/mountbridge`.

---

## Keyring setup

MountBridge stores passwords only in a **Secret Service** keyring (gnome-keyring,
KeePassXC, KWallet) or in KWallet directly. If none is running it doesn't save the
password, and tells you how to fix it. It never uses `python-keyring`'s other
backends, some of which write passwords to a file.

On Xfce:

1. `sudo apt install gnome-keyring libpam-gnome-keyring`
2. **Settings → Session and Startup → Advanced** → tick **Launch GNOME services on startup**
3. Log out and back in

Up to 1.5.0, if no keyring was running and the `python3-keyrings.alt` package was
installed, passwords could end up unencrypted in
`~/.local/share/python_keyring/keyring_pass.cfg`. MountBridge moves its own entries
from there into the keyring at startup and tells you. If that file was ever backed
up or synced, change those passwords.

---

## Configuration

Config lives in `~/.config/mountbridge/mounts.json`. Passwords are **not** stored there — they live exclusively in the system keyring under service name `mountbridge`.

### Example entry

```json
{
  "id": "a1b2c3d4",
  "name": "Home NAS",
  "mount_type": "nfs",
  "host": "192.168.1.10",
  "remote_path": "/export/media",
  "local_path": "/home/ben/mnt/home-nas",
  "options": "rw,hard",
  "auto_mount": true,
  "roaming": false,
  "created_at": "2024-11-01T09:00:00"
}
```

`roaming: true` adds `softerr,timeo=50,retrans=2` to NFS and `echo_interval=10`
to SMB (overriding `hard`/`soft` in `options`). The trade-off: a program that
ignores write errors can lose data if the server disappears mid-write.

---

## Project structure

```
mountbridge/
├── mountbridge/           # Python package
│   ├── __init__.py
│   ├── cli.py             # Entry point: --version/--help without GTK
│   ├── constants.py       # APP_ID, paths, GTK CSS
│   ├── models.py          # MountConfig, LiveMount, enums
│   ├── settings.py        # Mount types on/off (settings.json)
│   ├── store.py           # ConfigStore (JSON) + CredentialStore (keyring)
│   ├── ops.py             # MountOps + LiveMountScanner
│   ├── parsing.py         # Pure parsers/validators (mountinfo, discovery output)
│   ├── desktop.py         # Which desktop is running (KDE or not)
│   ├── discovery.py       # Avahi/smbclient/showmount discovery
│   ├── widgets.py         # GTK widget classes
│   └── window.py          # MainWindow + MountBridgeApp
├── debian/                # Debian packaging (make deb)
├── data/
│   ├── mountbridge-helper # Root helper for NFS/SMB
│   ├── mountbridge.desktop
│   ├── mountbridge.sudoers
│   ├── mountbridge-servicemenu.desktop  # Dolphin: "Add to MountBridge…"
│   ├── umount.mountbridge # Lets users `umount` their own NFS/SMB shares
│   └── icons/mountbridge.svg
├── tests/                 # pytest suite (no display needed)
├── install.sh
├── Makefile
├── pyproject.toml
└── README.md
```

---

## Uninstalling

Debian package:

```bash
sudo apt remove mountbridge     # keeps /etc/sudoers.d/mountbridge (a config file)
sudo apt purge mountbridge      # removes it too; the mountbridge group is kept
```

`install.sh` install:

```bash
pipx uninstall mountbridge
rm -f ~/.local/share/applications/mountbridge.desktop
rm -f ~/.local/share/icons/hicolor/scalable/apps/mountbridge.svg
rm -f ~/.config/autostart/mountbridge.desktop
rm -f ~/.local/share/kio/servicemenus/mountbridge.desktop
sudo rm -f /etc/sudoers.d/mountbridge /usr/local/libexec/mountbridge-helper \
           /usr/sbin/umount.mountbridge
```

Your mount definitions stay in `~/.config/mountbridge/` either way; delete that
directory to remove them.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## License

[GNU General Public License v3.0](LICENSE)
