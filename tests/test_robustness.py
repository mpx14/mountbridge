"""Bad input and failing system calls: nothing here may raise, hang or lose data."""
import json
import os
import pwd
import subprocess
import sys
import types

import pytest

from mountbridge import bookmarks, ops, store
from mountbridge.models import MountConfig
from tests.conftest import ROOT


def entry(**kw):
    return {**dict(id="a1", name="n", mount_type="nfs", host="h", remote_path="/x",
                   local_path="/home/ben/mnt/n"), **kw}


@pytest.fixture
def cfgdir(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(store, "CONFIG_FILE", tmp_path / "mounts.json")
    return tmp_path


def write(cfgdir, *entries):
    (cfgdir / "mounts.json").write_text(json.dumps({"mounts": list(entries)}))


# ── Bookmarks ────────────────────────────────────────────────────────────────

def test_bookmarks_survive_foreign_lines(tmp_path):
    f = tmp_path / "bookmarks"
    foreign = (b"file:///tmp/caf\xe9 caf\xe9\nsftp://[::1/x broken\n"
               b"file:///a A\xe2\x80\xa8B\x0cC\nfile:///crlf D\r\n")
    f.write_bytes(foreign)
    assert bookmarks.has("/a", f) and not bookmarks.has("/nope", f)
    bookmarks.add("/home/ben/mnt/nas", "NAS", f)
    assert f.read_bytes() == foreign + b"file:///home/ben/mnt/nas NAS\n"
    bookmarks.remove("/home/ben/mnt/nas", f)
    assert f.read_bytes() == foreign


# ── Configuration ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", [
    entry(local_path=None), entry(name=7), entry(id=""), entry(port="x"), entry(username=["u"]),
    {"id": "b"}, None, "text",
])
def test_one_bad_entry_is_skipped_and_the_file_kept(cfgdir, bad):
    write(cfgdir, entry(id="a"), bad, entry(id="c"))
    s = store.ConfigStore()
    assert [m.id for m in s.mounts] == ["a", "c"]
    backup, = cfgdir.glob("mounts.json.bad-*")
    assert len(json.loads(backup.read_text())["mounts"]) == 3
    assert "1 of 3" in s.load_warning and str(backup) in s.load_warning


def test_repeated_starts_keep_one_backup(cfgdir, monkeypatch):
    write(cfgdir, entry(id="a"), None)
    stamps = iter(("1", "2"))
    monkeypatch.setattr(store.time, "strftime", lambda _: next(stamps))
    store.ConfigStore()
    assert "bad-1" in store.ConfigStore().load_warning
    assert len(list(cfgdir.glob("*.bad-*"))) == 1


def test_harmless_oddities_still_load(cfgdir):
    write(cfgdir, entry(options=None, auto_mount=None, created_at=None, port="2222", future=1))
    s = store.ConfigStore()
    m, = s.mounts
    assert (m.options, m.auto_mount, m.created_at, m.port) == ("", False, "", 2222)
    assert s.load_warning is None and not list(cfgdir.glob("*.bad-*"))


@pytest.mark.parametrize("text", ["[]", '{"mounts": null}', "\udcff", "nope"])
def test_unusable_file_is_set_aside(cfgdir, text):
    (cfgdir / "mounts.json").write_bytes(text.encode("utf-8", "surrogateescape"))
    s = store.ConfigStore()
    assert s.mounts == [] and s.load_warning and len(list(cfgdir.glob("*.bad-*"))) == 1


def test_unusable_file_that_cannot_be_moved(cfgdir, monkeypatch):
    (cfgdir / "mounts.json").write_text("nope")

    def denied(*a):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr("pathlib.Path.rename", denied)
    assert "Permission denied" in store.ConfigStore().load_warning


@pytest.mark.parametrize("change", [
    lambda s: s.add(MountConfig(**entry(id="new"))),
    lambda s: s.update(MountConfig(**entry(id="a", name="renamed"))),
    lambda s: s.delete("a"),
])
def test_failed_save_leaves_memory_matching_disk(cfgdir, monkeypatch, change):
    write(cfgdir, entry(id="a"))
    s = store.ConfigStore()

    def full(*a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(store.os, "replace", full)
    with pytest.raises(OSError):
        change(s)
    assert [(m.id, m.name) for m in s.mounts] == [("a", "n")]
    assert not list(cfgdir.glob(".mounts.*"))


# ── Command output ───────────────────────────────────────────────────────────

def test_non_utf8_output_keeps_the_exit_status():
    o = ops.MountOps(None)
    assert o._run(["printf", r"\351"], 5) == (True, "OK")
    ok, msg = o._run(["sh", "-c", r"printf 'caf\351 denied' >&2; exit 3"], 5)
    assert not ok and "denied" in msg and "codec" not in msg


def test_helper_non_utf8_output(helper, capfd):
    assert helper.run(["sh", "-c", r"printf 'caf\351' >&2; exit 32"]) == 32
    assert "caf" in capfd.readouterr().err


def test_helper_reports_os_errors_without_a_traceback(helper, monkeypatch, capsys):
    def missing(*a):
        raise FileNotFoundError(2, "No such file or directory", "mount")
    monkeypatch.setattr(helper, "do_umount", missing)
    assert helper.main(["umount", "x"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("mountbridge-helper: ") and "mount" in err and "Traceback" not in err


def test_helper_refuses_uid_without_account(helper, monkeypatch):
    monkeypatch.setenv("SUDO_UID", "4000000001")
    monkeypatch.setenv("SUDO_GID", "4000000001")
    with pytest.raises(helper.Refused):
        helper.caller()


def test_version_works_for_a_uid_without_account():
    code = ("import pwd, sys\n"
            "def none(uid): raise KeyError(uid)\n"
            "pwd.getpwuid = none\n"
            "from mountbridge.cli import main\n"
            "sys.argv = ['mountbridge', '--version']\n"
            "sys.exit(main())")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                       env={**os.environ, "HOME": "/tmp", "PYTHONPATH": str(os.getcwd())})
    assert r.returncode == 0, r.stderr


def test_current_user_without_account(monkeypatch):
    def none(uid):
        raise KeyError(uid)
    monkeypatch.setattr(pwd, "getpwuid", none)
    assert ops.current_user() == str(os.getuid())


# ── Discovery always answers ─────────────────────────────────────────────────

@pytest.fixture
def discovery(monkeypatch):
    """discovery.py with GLib stubbed and threads run inline."""
    try:
        from mountbridge import discovery as d
    except ImportError:
        glib = types.SimpleNamespace(idle_add=None)
        monkeypatch.setitem(sys.modules, "gi", types.ModuleType("gi"))
        repo = types.ModuleType("gi.repository")
        repo.GLib = glib
        monkeypatch.setitem(sys.modules, "gi.repository", repo)
        from mountbridge import discovery as d
    monkeypatch.setattr(d, "GLib", types.SimpleNamespace(idle_add=lambda f, *a: f(*a)))

    class Inline:
        def __init__(self, target, daemon):
            self.start = target
    monkeypatch.setattr(d.threading, "Thread", Inline)
    return d


def test_discovery_non_utf8_output(discovery):
    out, err = discovery._run_full(["printf", r"Disk|Caf\351|\n"])
    assert out.startswith("Disk|Caf") and err == ""


def test_discovery_with_a_stale_runtime_dir(discovery, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "gone"))
    monkeypatch.setattr(discovery, "_run_full", lambda *a, **k: ("Disk|media|\n", ""))
    got = []
    discovery.Discovery().smb_shares("nas", "u", "p", lambda *a: got.append(a))
    assert got == [("nas", ["media"], None)]


def test_discovery_failure_reaches_the_callback(discovery, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(discovery, "_run_full", boom)
    got = []
    d = discovery.Discovery()
    d.smb_shares("nas", "", "", lambda *a: got.append(a))
    d.smb_broadcast(lambda *a: got.append(a))
    d.nfs_exports("nas", lambda *a: got.append(a))
    assert got[0][:2] == ("nas", []) and "boom" in got[0][2]
    assert got[1:] == [([],), ("nas", [])]
