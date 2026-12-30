"""Persistent storage: JSON config and keyring credentials."""
import base64
import configparser
import importlib
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .constants import CONFIG_DIR, CONFIG_FILE, KEYRING_SVC
from .desktop import is_kde
from .models import MountConfig


class CredentialError(Exception):
    """The keyring is unavailable, locked, or refused the request."""


class NoSecureKeyring(CredentialError):
    """Neither Secret Service nor KWallet is running."""

    def __init__(self):
        super().__init__("No secure keyring is running.")


def keyring_help() -> str:
    """How to get a secure keyring on this desktop."""
    if is_kde():
        return ("Turn on KWallet: System Settings → KDE Wallet → "
                "\"Enable the KDE wallet subsystem\". Then log out and back in.")
    return ("To fix this:\n"
            "1. sudo apt install gnome-keyring libpam-gnome-keyring\n"
            "2. On Xfce: Settings → Session and Startup → Advanced → tick "
            "\"Launch GNOME services on startup\"\n"
            "3. Log out and back in\n\n"
            "KeePassXC with its Secret Service integration turned on works too.")


class CredentialStore:
    """Stores passwords in Secret Service or KWallet, and nowhere else.

    keyring.get_keyring() isn't used: with no secure keyring running it can pick
    keyrings.alt's PlaintextKeyring, which writes base64 to a file, or whatever
    keyringrc.cfg or PYTHON_KEYRING_BACKEND names.
    """

    def __init__(self):
        self._backend = None

    @staticmethod
    def _secure_backends() -> list:
        out = []
        for module, cls in (("SecretService", "Keyring"), ("kwallet", "DBusKeyring")):
            try:
                out.append(getattr(importlib.import_module(f"keyring.backends.{module}"), cls))
            except (ImportError, AttributeError):
                pass
        return out

    def _kr(self):
        """The usable secure backend python-keyring itself would prefer."""
        if self._backend is None:
            usable = []
            for cls in self._secure_backends():
                try:
                    usable.append((float(cls.priority), cls))  # raises if it isn't running
                except Exception:
                    continue
            if not usable:
                raise NoSecureKeyring()
            self._backend = max(usable, key=lambda u: u[0])[1]()
        return self._backend

    def check(self):
        """Raises NoSecureKeyring if passwords can't be stored securely right now."""
        self._kr()

    def _call(self, method: str, *args):
        backend = self._kr()
        try:
            return getattr(backend, method)(KEYRING_SVC, *args)
        except Exception as e:
            self._backend = None  # it may have been restarted or replaced: look again
            raise CredentialError(f"Keyring unavailable or locked: {e}") from e

    def store(self, mount_id: str, password: str):
        """Save a password. Raises CredentialError if the keyring can't store it."""
        self._call("set_password", mount_id, password)

    def get(self, mount_id: str) -> Optional[str]:
        """Return the stored password, or None if there is none.

        Raises CredentialError if the keyring itself fails, so callers don't
        silently fall back to an empty password / guest login.
        """
        pw = self._call("get_password", mount_id)
        if pw is None:  # auto-mount can get here before migrate_legacy has run
            pw = read_legacy().get(mount_id)
        return pw

    def delete(self, mount_id: str):
        """Delete a password. Having none stored is fine; raises CredentialError if it
        may still be there."""
        forget_legacy({mount_id})
        if self._call("get_password", mount_id) is not None:
            self._call("delete_password", mount_id)


# ── Passwords older versions left in plaintext ───────────────────────────────

def legacy_file() -> Path:
    """Where keyrings.alt's PlaintextKeyring keeps every application's passwords."""
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(base) / "python_keyring" / "keyring_pass.cfg"


def _legacy_config() -> configparser.RawConfigParser:
    cfg = configparser.RawConfigParser()
    try:
        cfg.read(legacy_file(), encoding="utf-8")
    except (OSError, configparser.Error, UnicodeDecodeError) as e:
        print(f"[keyring] can't read {legacy_file()}: {e}", file=sys.stderr)
        return configparser.RawConfigParser()
    return cfg


def read_legacy() -> Dict[str, str]:
    """{mount id: password} for MountBridge's entries in the plaintext file."""
    cfg, found = _legacy_config(), {}
    if cfg.has_section(KEYRING_SVC):
        for mount_id, value in cfg.items(KEYRING_SVC):
            try:
                found[mount_id] = base64.b64decode("".join(value.split()), validate=True).decode()
            except ValueError:
                continue  # not in PlaintextKeyring's format; leave it alone
    return found


def forget_legacy(mount_ids: Iterable[str]):
    """Remove entries from the plaintext file, keeping other applications' ones.
    Raises CredentialError if the file can't be rewritten."""
    cfg = _legacy_config()
    if not cfg.has_section(KEYRING_SVC):
        return
    # A list, not any(): every id has to be removed, not just the first.
    if not any([cfg.remove_option(KEYRING_SVC, i) for i in mount_ids]):
        return
    if not cfg.options(KEYRING_SVC):
        cfg.remove_section(KEYRING_SVC)
    target = os.path.realpath(legacy_file())
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".keyring_pass.")  # 0600
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            cfg.write(f)
        os.replace(tmp, target)
    except OSError as e:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
        raise CredentialError(f"Can't remove passwords from {target}: {e.strerror or e}") from e


def migrate_legacy(creds: CredentialStore) -> int:
    """Move plaintext passwords into the secure keyring. Returns how many were moved.

    An entry is removed from the file only after reading it back from the keyring.
    One already in the keyring wins, as that is the one in use.
    """
    done = set()
    try:
        for mount_id, password in read_legacy().items():
            if creds._call("get_password", mount_id) is None:
                creds.store(mount_id, password)
                if creds._call("get_password", mount_id) != password:
                    raise CredentialError("The keyring didn't return the password just saved.")
            done.add(mount_id)
    finally:
        forget_legacy(done)
    return len(done)


class ConfigStore:
    """Reads and writes mount configurations to ~/.config/mountbridge/mounts.json."""

    def __init__(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(CONFIG_DIR, 0o700)
        self.mounts: List[MountConfig] = []
        self.load_warning: Optional[str] = None
        self._load()

    def _load(self):
        if not CONFIG_FILE.exists():
            return
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            entries = raw.get("mounts", []) if isinstance(raw, dict) else None
            if not isinstance(entries, list):
                raise ValueError("no list of mounts in it")
        except (OSError, ValueError) as e:
            # Keep the unreadable file rather than overwriting it on the next save.
            self._warn(f"Your mounts could not be read ({e}).", CONFIG_FILE.rename)
            return
        skipped = []
        for n, entry in enumerate(entries, 1):
            try:
                self.mounts.append(MountConfig.from_dict(entry))
            except ValueError as e:
                name = entry.get("name") if isinstance(entry, dict) else None
                skipped.append(f"{name or f'entry {n}'}: {e}")
        if skipped:
            self._warn(f"{len(skipped)} of {len(entries)} saved mounts could not be read and "
                       f"were skipped ({'; '.join(skipped)}).",
                       lambda to: shutil.copy2(CONFIG_FILE, to), copy=True)

    def _warn(self, msg: str, keep, copy: bool = False):
        """Set load_warning, keeping the original file with keep(destination)."""
        backup = CONFIG_FILE.with_name(f"mounts.json.bad-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            data = CONFIG_FILE.read_bytes()
            same = [p for p in CONFIG_DIR.glob("mounts.json.bad-*") if p.read_bytes() == data]
            if same and copy:  # already kept at an earlier start
                backup = same[0]
            else:
                keep(backup)
            msg += f" The original file is kept as {backup}."
        except OSError as e:
            msg += (f" It couldn't be backed up ({e.strerror or e}), so copy {CONFIG_FILE} "
                    "somewhere safe before changing any mount.")
        self.load_warning = msg
        print(f"[config] {msg}", file=sys.stderr)

    def save(self):
        """Atomic write: temp file in the same directory, fsync, rename."""
        data = json.dumps({"mounts": [m.to_dict() for m in self.mounts]}, indent=2)
        fd, tmp = tempfile.mkstemp(dir=CONFIG_DIR, prefix=".mounts.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, CONFIG_FILE)
        except BaseException:
            os.unlink(tmp)
            raise

    def get(self, mid: str) -> Optional[MountConfig]:
        return next((m for m in self.mounts if m.id == mid), None)

    def _commit(self, mounts: List[MountConfig]):
        """Replace the list and save it. If saving fails, keep the old list and raise
        OSError, so what's in memory always matches the file."""
        old, self.mounts = self.mounts, mounts
        try:
            self.save()
        except BaseException:
            self.mounts = old
            raise

    def add(self, m: MountConfig):
        self._commit(self.mounts + [m])

    def update(self, m: MountConfig):
        """Replace the mount with m's id. Pass a new object, not the stored one modified."""
        self._commit([m if x.id == m.id else x for x in self.mounts])

    def delete(self, mid: str):
        self._commit([m for m in self.mounts if m.id != mid])
