import json
import stat

import pytest

from mountbridge import store
from mountbridge.models import MountConfig


def make(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(store, "CONFIG_FILE", tmp_path / "mounts.json")
    return store.ConfigStore()


def m(i):
    return MountConfig(id=i, name=i, mount_type="nfs", host="h", remote_path="/x", local_path="/l")


def test_roundtrip_and_permissions(monkeypatch, tmp_path):
    s = make(monkeypatch, tmp_path)
    s.add(m("a"))
    s.add(m("b"))
    assert [x.id for x in make(monkeypatch, tmp_path).mounts] == ["a", "b"]
    assert (tmp_path / "mounts.json").stat().st_mode & 0o077 == 0
    assert not list(tmp_path.glob(".mounts.*.tmp"))


def test_corrupt_config_is_preserved_not_overwritten(monkeypatch, tmp_path):
    (tmp_path / "mounts.json").write_text('{"mounts": [ truncated')
    s = make(monkeypatch, tmp_path)
    assert s.mounts == [] and s.load_warning
    backups = list(tmp_path.glob("mounts.json.bad-*"))
    assert len(backups) == 1 and "truncated" in backups[0].read_text()
    s.add(m("new"))
    assert json.loads((tmp_path / "mounts.json").read_text())["mounts"][0]["id"] == "new"


def test_keyring_store_failure_raises(monkeypatch):
    class Broken:
        def set_password(self, *a):
            raise RuntimeError("No recommended backend was available")

    cs = store.CredentialStore()
    monkeypatch.setattr(cs, "_kr", lambda: Broken())
    with pytest.raises(store.CredentialError, match="No recommended backend"):
        cs.store("id", "pw")


# ── Secure backends only ─────────────────────────────────────────────────────

class Memory:
    """A stand-in secure keyring."""
    priority = 5
    data: dict = {}

    def __init__(self):
        type(self).data = {}

    def set_password(self, svc, user, pw):
        self.data[svc, user] = pw

    def get_password(self, svc, user):
        return self.data.get((svc, user))

    def delete_password(self, svc, user):
        del self.data[svc, user]


class _NotRunning(type):
    @property
    def priority(cls):
        raise RuntimeError("not running")


class Down(metaclass=_NotRunning):
    pass


def creds(monkeypatch, *backends):
    cs = store.CredentialStore()
    monkeypatch.setattr(cs, "_secure_backends", lambda: list(backends))
    return cs


def plaintext(monkeypatch, tmp_path, text):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    f = store.legacy_file()
    f.parent.mkdir()
    f.write_text(text)
    return f


# "hunter2" and "keep", as keyrings.alt writes them
LEGACY = "[mountbridge]\nabcd1234 = \n\taHVudGVyMg==\n\n[other]\nuser = \n\ta2VlcA==\n\n"


def test_refuses_without_a_secure_keyring(monkeypatch):
    cs = creds(monkeypatch, Down)
    for call in (cs.check, lambda: cs.get("a"), lambda: cs.store("a", "p"),
                 lambda: cs.delete("a")):
        with pytest.raises(store.NoSecureKeyring):
            call()


def test_ignores_an_insecure_default_backend(monkeypatch):
    keyring = pytest.importorskip("keyring")
    monkeypatch.setattr(keyring, "get_keyring", lambda: pytest.fail("default backend used"))
    monkeypatch.setattr(keyring, "set_password", lambda *a: pytest.fail("default backend used"))
    names = {c.__module__ for c in store.CredentialStore._secure_backends()}
    assert names <= {"keyring.backends.SecretService", "keyring.backends.kwallet"}
    with pytest.raises(store.NoSecureKeyring):
        creds(monkeypatch).store("a", "p")


def test_highest_priority_wins_and_late_start_is_noticed(monkeypatch):
    class Better(Memory):
        priority = 5.1
    assert isinstance(creds(monkeypatch, Down, Memory, Better)._kr(), Better)
    cs = creds(monkeypatch, Down)
    with pytest.raises(store.NoSecureKeyring):
        cs.check()
    monkeypatch.setattr(cs, "_secure_backends", lambda: [Memory])
    cs.check()


def test_delete(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    cs = creds(monkeypatch, Memory)
    cs.delete("never-stored")
    cs.store("a", "p")
    cs.delete("a")
    assert cs.get("a") is None

    def locked(*a):
        raise RuntimeError("locked")
    cs.store("a", "p")
    monkeypatch.setattr(Memory, "delete_password", locked)
    with pytest.raises(store.CredentialError, match="locked"):
        cs.delete("a")


def test_migrates_and_scrubs_plaintext(monkeypatch, tmp_path):
    f = plaintext(monkeypatch, tmp_path, LEGACY)
    cs = creds(monkeypatch, Memory)
    assert cs.get("abcd1234") == "hunter2"  # usable even before migration
    assert store.migrate_legacy(cs) == 1
    assert Memory.data == {("mountbridge", "abcd1234"): "hunter2"}
    text = f.read_text()
    assert "mountbridge" not in text and "aHVudGVyMg" not in text and "a2VlcA==" in text
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert store.migrate_legacy(cs) == 0 and len(list(f.parent.iterdir())) == 1


def test_migration_keeps_the_password_already_in_the_keyring(monkeypatch, tmp_path):
    f = plaintext(monkeypatch, tmp_path, LEGACY)
    cs = creds(monkeypatch, Memory)
    cs.store("abcd1234", "newer")
    store.migrate_legacy(cs)
    assert cs.get("abcd1234") == "newer" and "mountbridge" not in f.read_text()


def test_plaintext_untouched_if_the_keyring_fails(monkeypatch, tmp_path):
    f = plaintext(monkeypatch, tmp_path, LEGACY)
    with pytest.raises(store.NoSecureKeyring):
        store.migrate_legacy(creds(monkeypatch, Down))

    class Forgetful(Memory):
        def set_password(self, *a):
            pass
    with pytest.raises(store.CredentialError):
        store.migrate_legacy(creds(monkeypatch, Forgetful))
    assert f.read_text() == LEGACY


def test_deleting_a_mount_scrubs_its_plaintext_password(monkeypatch, tmp_path):
    f = plaintext(monkeypatch, tmp_path, LEGACY)
    with pytest.raises(store.NoSecureKeyring):
        creds(monkeypatch, Down).delete("abcd1234")
    assert "mountbridge" not in f.read_text()


@pytest.mark.parametrize("text", ["garbage", "[mountbridge]\nx = !!!\n", "[mountbridge", ""])
def test_unreadable_plaintext_file_is_left_alone(monkeypatch, tmp_path, text):
    f = plaintext(monkeypatch, tmp_path, text)
    assert store.read_legacy() == {} and store.migrate_legacy(creds(monkeypatch, Memory)) == 0
    assert f.read_text() == text
