import json

import pytest

from mountbridge.settings import ALL_TYPES, Settings


def test_defaults_to_everything_on(tmp_path):
    s = Settings(tmp_path / "s.json")
    assert s.enabled == set(ALL_TYPES) and not (tmp_path / "s.json").exists()


def test_roundtrip(tmp_path):
    f = tmp_path / "s.json"
    Settings(f).set_enabled("nfs", False)
    s = Settings(f)
    assert not s.is_enabled("nfs") and s.is_enabled("smb") and s.is_enabled("sshfs")
    s.set_enabled("nfs", True)
    assert Settings(f).enabled == set(ALL_TYPES)
    assert [p.name for p in tmp_path.iterdir()] == ["s.json"]


def test_last_type_stays_on(tmp_path):
    s = Settings(tmp_path / "s.json")
    s.set_enabled("nfs", False)
    s.set_enabled("smb", False)
    with pytest.raises(ValueError):
        s.set_enabled("sshfs", False)
    assert s.enabled == {"sshfs"}


@pytest.mark.parametrize("text", [
    "", "[]", "null", '{"disabled_types": null}', "{}", '{"disabled_types": [["x"], 3]}',
    json.dumps({"disabled_types": list(ALL_TYPES)}),
])
def test_bad_file_means_everything_on(tmp_path, text):
    (tmp_path / "s.json").write_text(text)
    assert Settings(tmp_path / "s.json").enabled == set(ALL_TYPES)


def test_failed_save_changes_nothing(tmp_path, monkeypatch):
    s = Settings(tmp_path / "s.json")

    def boom(*a):
        raise OSError("disk full")
    monkeypatch.setattr("mountbridge.settings.os.replace", boom)
    with pytest.raises(OSError):
        s.set_enabled("nfs", False)
    assert s.is_enabled("nfs") and not list(tmp_path.iterdir())
