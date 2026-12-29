"""Application settings (~/.config/mountbridge/settings.json).

Kept apart from mounts.json so older versions, which rewrite that file, can't drop them.
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional

from .constants import CONFIG_DIR
from .models import MountType

ALL_TYPES = tuple(t.value for t in MountType)  # nfs, smb, sshfs


class Settings:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or CONFIG_DIR / "settings.json"
        self.enabled = set(ALL_TYPES)
        self._load()

    def _load(self):
        try:
            off = json.loads(self.path.read_text(encoding="utf-8"))["disabled_types"]
            enabled = set(ALL_TYPES) - {t for t in off if isinstance(t, str)}
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"[settings] ignoring {self.path}: {e}", file=sys.stderr)
            return
        self.enabled = enabled or set(ALL_TYPES)

    def is_enabled(self, mount_type: str) -> bool:
        # An unknown type (from a newer version) stays visible rather than vanishing.
        return mount_type in self.enabled or mount_type not in ALL_TYPES

    def set_enabled(self, mount_type: str, on: bool):
        """Change one type and save. At least one type always stays on.
        Raises OSError, leaving the setting unchanged, if it can't be saved."""
        new = self.enabled | {mount_type} if on else self.enabled - {mount_type}
        if not new:
            raise ValueError("at least one mount type must stay enabled")
        self._save(new)
        self.enabled = new

    def _save(self, enabled):
        # Stored as what's off, so a type added by a later version starts out on.
        data = json.dumps({"disabled_types": [t for t in ALL_TYPES if t not in enabled]}, indent=2)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".settings.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data + "\n")
            os.replace(tmp, self.path)
        except BaseException:
            os.unlink(tmp)
            raise
