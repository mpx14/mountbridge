import pytest

from mountbridge.desktop import is_kde


@pytest.mark.parametrize("value, want", [
    ("KDE", True), ("ubuntu:KDE", True), ("XFCE", False), ("", False), ("NOTKDE", False),
])
def test_is_kde(monkeypatch, value, want):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", value)
    assert is_kde() is want
