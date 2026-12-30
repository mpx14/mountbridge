"""data/umount.mountbridge and the uhelper registration that leads to it."""
import os
import pwd
import subprocess

import pytest

from tests.conftest import ROOT

ME = pwd.getpwuid(os.getuid()).pw_name  # what `id -un` prints, whatever $USER says


@pytest.fixture
def hook(tmp_path):
    """Run the script with a stand-in for sudo that prints what it was asked to run."""
    (tmp_path / "sudo").write_text('#!/bin/sh\nprintf "%s\\n" "$*"\n')
    (tmp_path / "sudo").chmod(0o755)
    script = tmp_path / "umount.mountbridge"
    script.write_text((ROOT / "data" / "umount.mountbridge").read_text()
                      .replace("@HELPER@", "/helper"))

    def run(*args):
        return subprocess.run(["sh", str(script), *args], capture_output=True, text=True,
                              env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    return run


@pytest.mark.parametrize("args, want", [
    ([], ""), (["-n"], ""), (["-l"], " --lazy"), (["-nlf"], " --force"),
    (["-f", "-l"], " --force"), (["-t", "cifs"], ""), (["-N", "/proc/1/ns/mnt"], ""),
])
def test_hook_calls_helper(hook, args, want):
    r = hook(f"/mnt/mountbridge/{ME}/media", *args)
    assert r.returncode == 0 and r.stdout == f"-n /helper umount media{want}\n"


@pytest.mark.parametrize("path", ["", "/etc", "/mnt/mountbridge/someone-else/media",
                                  "/mnt/mountbridge"])
def test_hook_refuses_other_paths(hook, path):
    r = hook(path)
    assert r.returncode == 1 and not r.stdout


def test_register_uhelper(helper, monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(helper, "mount_source", lambda p: "//nas/media")
    monkeypatch.setattr(helper.subprocess, "run", fake_run)
    monkeypatch.setattr(helper, "UMOUNT_HOOK", str(tmp_path / "missing"))
    assert helper.register_uhelper("cifs", "/m") is False and not calls
    monkeypatch.setattr(helper, "UMOUNT_HOOK", str(tmp_path))
    assert helper.register_uhelper("cifs", "/m") is True
    assert calls == [["mount", "-f", "-i", "-t", "cifs", "-o", "uhelper=mountbridge",
                      "--", "//nas/media", "/m"]]


def test_register_uhelper_never_raises(helper, monkeypatch, tmp_path):
    monkeypatch.setattr(helper, "UMOUNT_HOOK", str(tmp_path))
    monkeypatch.setattr(helper, "mount_source", lambda p: "//nas/media")

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("mount", 5)
    monkeypatch.setattr(helper.subprocess, "run", boom)
    assert helper.register_uhelper("cifs", "/m") is False
