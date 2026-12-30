"""Data model classes."""
import dataclasses
from enum import Enum
from typing import Optional


class MountType(str, Enum):
    NFS   = "nfs"
    SMB   = "smb"
    SSHFS = "sshfs"


class MountStatus(str, Enum):
    MOUNTED   = "on"
    UNMOUNTED = "off"
    BUSY      = "busy"
    ERROR     = "err"


@dataclasses.dataclass
class MountConfig:
    id:          str
    name:        str
    mount_type:  str
    host:        str
    remote_path: str
    local_path:  str
    username:    Optional[str] = None
    domain:      Optional[str] = None
    port:        Optional[int] = None
    ssh_key:     Optional[str] = None
    options:     str           = ""
    auto_mount:  bool          = False
    created_at:  str           = ""
    roaming:     bool          = False   # fail fast; reconnect after network changes

    def wants_password(self) -> bool:
        """Could this mount log in with a saved password? Guest SMB, NFS and SSH keys don't."""
        if self.mount_type == MountType.SMB:
            return bool(self.username)
        return self.mount_type == MountType.SSHFS and not self.ssh_key

    def to_dict(self):
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict):
        """Build from JSON. Unknown keys are ignored and null means the default; anything
        the application couldn't work with later raises ValueError here."""
        if not isinstance(d, dict):
            raise ValueError("not an object")
        kw = {}
        for f in dataclasses.fields(cls):
            v = d.get(f.name)
            if v is None:
                if f.default is dataclasses.MISSING:
                    raise ValueError(f"{f.name} is missing")
                continue
            if f.name == "port":
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    raise ValueError(f"port is not a number: {v!r}") from None
            elif f.name in ("auto_mount", "roaming"):
                v = bool(v)
            elif not isinstance(v, str):
                raise ValueError(f"{f.name} is not text: {v!r}")
            elif not v and f.name in ("id", "name", "mount_type", "host", "local_path"):
                raise ValueError(f"{f.name} is empty")
            kw[f.name] = v
        return cls(**kw)


class LiveMount:
    """A network mount active in /proc/mounts but not tracked in config."""

    def __init__(self, mount_type: str, device: str, local_path: str,
                 host: str, remote_path: str, options: str,
                 username: Optional[str] = None, port: Optional[int] = None):
        self.mount_type  = mount_type
        self.device      = device
        self.local_path  = local_path
        self.host        = host
        self.remote_path = remote_path
        self.options     = options
        self.username    = username
        self.port        = port
