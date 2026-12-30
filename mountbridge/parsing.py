"""Pure parsing and validation helpers — no GTK, no I/O side effects.

Everything here is covered by tests/ and must stay importable without gi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

# ── /proc/self/mountinfo ─────────────────────────────────────────────────────

_OCTAL = re.compile(r"\\([0-7]{3})")


def unescape(s: str) -> str:
    r"""Decode the kernel's octal escapes (\040 space, \011 tab, \012 newline, \134 backslash)."""
    return _OCTAL.sub(lambda m: chr(int(m.group(1), 8)), s)


@dataclass(frozen=True)
class MountEntry:
    mountpoint: str
    fstype: str
    source: str
    options: str  # per-mount options + superblock options, comma-joined


def parse_mountinfo(text: str) -> list[MountEntry]:
    """Parse /proc/self/mountinfo. See proc(5).

    Format: id parent maj:min root mountpoint mount_opts [optional...] - fstype source super_opts
    """
    out: list[MountEntry] = []
    for line in text.splitlines():
        pre, sep, post = line.partition(" - ")
        if not sep:
            continue
        left, right = pre.split(), post.split()
        if len(left) < 6 or len(right) < 2:
            continue
        super_opts = right[2] if len(right) > 2 else ""
        out.append(MountEntry(
            mountpoint=unescape(left[4]),
            fstype=right[0],
            source=unescape(right[1]),
            options=",".join(o for o in (left[5], super_opts) if o),
        ))
    return out


def read_mounts(path: str = "/proc/self/mountinfo") -> list[MountEntry]:
    """Read the mount table. Never stats any mountpoint, so a hung NFS server cannot block it."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return parse_mountinfo(f.read())
    except OSError:
        return []


# ── Names and hosts ──────────────────────────────────────────────────────────

_SLUG_BAD = re.compile(r"[^a-z0-9._-]+")


def slugify(name: str, fallback: str = "mount") -> str:
    """Turn a display name into a safe single path component: [a-z0-9._-], max 64 chars."""
    s = _SLUG_BAD.sub("-", name.lower()).strip("-._")[:64].strip("-._")
    return s or fallback


_LABEL = r"[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?"
_HOST = re.compile(rf"^(?:{_LABEL}(?:\.{_LABEL})*\.?|\[[0-9A-Fa-f:.]+\])$")


def valid_host(host: str) -> bool:
    """Hostname, IPv4 address or bracketed IPv6 address. Rejects leading '-' (option injection)."""
    return bool(host) and len(host) <= 253 and bool(_HOST.match(host))


def same_share(mtype: str, a: str | None, b: str | None) -> bool:
    """Do two remote paths name the same share? SMB names ignore case; NFS and SSHFS don't."""
    a, b = (a or "").strip("/"), (b or "").strip("/")
    return a.casefold() == b.casefold() if mtype == "smb" else a == b


# ── Share addresses (mountbridge --add) ──────────────────────────────────────

# KIO gives Windows hosts found by WS-Discovery this pseudo-domain; it tries
# <host>.local for them first, so do the same.
_WSD_SUFFIX = ".kio-discovery-wsd"
_URI_TYPES = {"smb": "smb", "cifs": "smb", "nfs": "nfs", "sftp": "sshfs", "fish": "sshfs"}


@dataclass(frozen=True)
class ShareURI:
    mount_type: str
    host: str
    path: str
    username: str | None = None
    domain: str | None = None
    port: int | None = None


def parse_share_uri(uri: str) -> ShareURI:
    """Turn a file manager address (smb://, sftp://, nfs://) into mount fields.

    A password in the address is ignored. Raises ValueError with a user-facing message.
    """
    try:
        u = urlsplit(uri)
        port = u.port
    except ValueError:
        raise ValueError(f"Not a valid address: {uri}") from None
    mtype = _URI_TYPES.get(u.scheme.lower())
    if not mtype:
        raise ValueError("Only smb://, sftp:// and nfs:// addresses can be added.")
    host = u.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    if host.endswith(_WSD_SUFFIX):
        host = host[:-len(_WSD_SUFFIX)] + ".local"
    if not valid_host(host):
        raise ValueError(f"No valid server name in the address: {u.scheme}://{host}")
    path = unquote(u.path)
    if any(ord(c) < 32 or ord(c) == 127 for c in path):
        raise ValueError("The address contains control characters.")
    if mtype == "smb":
        path = path.strip("/")
        if not path:
            raise ValueError(f"{host} is a server, not a share. Open it and pick a share.")
    elif mtype == "nfs" and path.strip("/") == "":
        raise ValueError(f"{host} is a server, not an export. Open it and pick an export.")
    # urlsplit().username keeps percent-escapes; SMB may carry DOMAIN;user.
    user, domain = unquote(u.username or ""), None
    if mtype == "smb" and ";" in user:
        domain, user = user.split(";", 1)
    return ShareURI(mtype, host, path or "/", user or None, domain or None, port)


# ── Discovery tool output ────────────────────────────────────────────────────

def parse_avahi(stdout: str) -> list[dict]:
    """Parse `avahi-browse -t -r -p _smb._tcp` output into unique hosts."""
    seen: dict[str, dict] = {}
    for line in stdout.splitlines():
        if not line.startswith("="):
            continue
        cols = line.split(";")
        if len(cols) < 9:
            continue
        host, addr = cols[6].strip(), cols[7].strip()
        if not valid_host(host) or host in seen:
            continue
        seen[host] = {"host": host, "share": None, "type": "smb", "detail": addr or "avahi"}
    return list(seen.values())


def parse_smbclient(stdout: str) -> list[str]:
    """Parse `smbclient -g -L host` (grepable) output: lines like `Disk|name|comment`."""
    shares = []
    for line in stdout.splitlines():
        parts = line.split("|")
        if len(parts) >= 2 and parts[0] == "Disk" and parts[1] and not parts[1].endswith("$"):
            shares.append(parts[1])
    return shares


_NT_STATUS = re.compile(r"NT_STATUS_[A-Z0-9_]+")

_SMB_ERRORS = {
    "NT_STATUS_LOGON_FAILURE":         "Login failed — check the username, password and domain.",
    "NT_STATUS_ACCESS_DENIED":         "Access denied — this account may not list shares.",
    "NT_STATUS_ACCOUNT_DISABLED":      "This account is disabled on the server.",
    "NT_STATUS_ACCOUNT_LOCKED_OUT":    "This account is locked out on the server.",
    "NT_STATUS_PASSWORD_EXPIRED":      "The password has expired on the server.",
    "NT_STATUS_HOST_UNREACHABLE":      "Host unreachable.",
    "NT_STATUS_IO_TIMEOUT":            "Timed out connecting to the host.",
    "NT_STATUS_CONNECTION_REFUSED":    "Connection refused — is SMB enabled on the host?",
    "NT_STATUS_BAD_NETWORK_NAME":      "The server has no such share.",
    "NT_STATUS_UNSUCCESSFUL":          "Could not connect to the host.",
}


def parse_smb_error(output: str) -> str | None:
    """Turn smbclient's NT_STATUS_* output into a user-facing message, or None if no error."""
    m = _NT_STATUS.search(output)
    if not m:
        return None
    return _SMB_ERRORS.get(m.group(0), m.group(0))


def parse_showmount(stdout: str) -> list[str]:
    """Parse `showmount -e --no-headers host` output. Export paths may contain spaces."""
    exports = []
    for line in stdout.splitlines():
        line = line.rstrip()
        if not line.startswith("/"):
            continue
        # The client list is the last whitespace-separated field.
        path = line.rsplit(None, 1)[0] if " " in line or "\t" in line else line
        exports.append(path.rstrip())
    return exports
