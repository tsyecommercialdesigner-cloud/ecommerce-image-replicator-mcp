"""Only synthetic credentials and temporary installation roots."""

import sys
from io import StringIO

import pytest

from image_replicator import config
from image_replicator import key_setup as wizard

pytestmark = pytest.mark.component
NAME = config.KEYS[0]
FAKE = "synthetic-'quote\\slash#value"


@pytest.fixture
def console(monkeypatch, tmp_path):
    monkeypatch.delenv(NAME, raising=False)
    monkeypatch.setattr(config, "windows_user_value", lambda _: None)
    tty = StringIO()
    monkeypatch.setattr(tty, "isatty", lambda: True)
    monkeypatch.setattr(sys, "stdin", tty)
    monkeypatch.setattr(sys, "__stdin__", tty)
    monkeypatch.setattr(wizard, "getpass", lambda _: FAKE)
    monkeypatch.setattr("builtins.input", lambda _: "YES")
    return tmp_path / ".env"


@pytest.mark.parametrize("source", ["进程环境", "Windows 用户环境", ".env"])
def test_first_install_preserves_source(console, source, monkeypatch, capsys):
    monkeypatch.setattr(config, "windows_user_value", lambda _: "synthetic-user")
    if source != "Windows 用户环境":
        monkeypatch.setenv(NAME, "synthetic-process")
    if source == ".env":
        console.write_bytes(f"{NAME}=synthetic-file".encode())
    prior = wizard._read(console)
    monkeypatch.setattr(wizard, "getpass", lambda _: pytest.fail("unexpected input"))
    assert wizard.configure(console.parent, first=True) == 0
    assert wizard._read(console) == prior
    output = capsys.readouterr().out
    assert source in output and "synthetic" not in output


@pytest.mark.parametrize("first", [True, False])
def test_create_skip_and_save(console, first, monkeypatch, capsys):
    with monkeypatch.context() as mock:
        mock.setattr(wizard, "getpass", lambda _: "")
        assert wizard.configure(console.parent, first=first) == 2
        assert not console.exists()
    assert wizard.configure(console.parent, first=first) == 0
    assert config.read_keys(console.parent) == {NAME: FAKE}
    assert "synthetic" not in str(capsys.readouterr())


@pytest.mark.parametrize("old", ["'synthetic#old'", "", "synthetic-old"])
def test_replace_only_key(console, old, monkeypatch, capsys):
    head = "\ufeff# keep\r\nZHENZHEN_GPTIMAGEGEN_API_KEY=synthetic-legacy\r\n\r\n"
    tail = " # retain\r\nOTHER='首行\r\n次行'"
    before = f"{head}export {NAME}={old}{tail}".encode()
    console.write_bytes(before)
    monkeypatch.setenv(NAME, "synthetic-process")
    with monkeypatch.context() as mock:
        mock.setattr("builtins.input", lambda _: "cancel")
        assert wizard.configure(console.parent, first=False) == 2
        assert console.read_bytes() == before
    assert wizard.configure(console.parent, first=False) == 0
    assert config.read_keys(console.parent) == {NAME: FAKE}
    data = console.read_bytes()
    assert data.startswith(head.encode()) and data.endswith(tail.encode())
    assert "synthetic" not in str(capsys.readouterr())


@pytest.mark.parametrize("bad", ["OTHER='broken", f"{NAME}=a\n{NAME}=b", f"{NAME}='a\nb'"])
def test_unsafe_config_unchanged(console, bad, capsys):
    console.write_bytes(bad.encode())
    assert wizard.configure(console.parent, first=False) == 1
    assert console.read_bytes() == bad.encode()
    assert "synthetic" not in str(capsys.readouterr())


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize(
    "bad", ["bad\nvalue", "x\0y", "x\ry", "x\t", "x\x7f", "x\u200b", "x\u00a0", "示例"]
)
def test_invalid_input(console, bad, first, monkeypatch, capsys):
    if not first:
        console.write_bytes(f"{NAME}=synthetic-old\r\nOTHER=kept\r\n".encode())
    before = wizard._read(console)
    monkeypatch.setattr(wizard, "getpass", lambda _: bad)
    assert wizard.configure(console.parent, first=first) == 1
    assert wizard._read(console) == before
    output = capsys.readouterr().out
    assert "ASCII" in output and bad not in output and "synthetic" not in output


def test_invalid_existing_key_does_not_fall_back(console, monkeypatch):
    monkeypatch.setenv(NAME, "synthetic-process")
    console.write_text(f"{NAME}=synthetic-file\u200b", encoding="utf8")
    with pytest.raises(ValueError, match="invalid credential"):
        config.read_keys(console.parent)


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("error", [ValueError, OSError, KeyboardInterrupt, EOFError])
def test_after_replace_unverified(console, monkeypatch, error, first, capsys):
    if not first:
        console.write_bytes(f"{NAME}=synthetic-old\nOTHER=kept\n".encode())

    def read_back(project):
        if project == console.parent:
            raise error(FAKE)
        return config.read_keys(project)

    monkeypatch.setattr(wizard, "read_keys", read_back)
    assert wizard.configure(console.parent, first=first) == 3
    assert config.read_keys(console.parent)[NAME] == FAKE
    if not first:
        assert console.read_bytes().endswith(b"OTHER=kept\n")
    output = capsys.readouterr().out
    assert "核对" in output and "取消" not in output and "synthetic" not in output


def test_interrupted_before_confirmation(console, monkeypatch):
    before = f"{NAME}=synthetic-old\n".encode()
    console.write_bytes(before)

    def interrupt(_):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)
    assert wizard.configure(console.parent, first=False) == 2
    assert console.read_bytes() == before


def test_changed_file_and_redirected_input(console, monkeypatch):
    def changed(_):
        console.write_bytes(b"OTHER=changed")
        return "YES"

    monkeypatch.setattr("builtins.input", changed)
    assert wizard.configure(console.parent, first=False) == 1
    assert console.read_bytes() == b"OTHER=changed"
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(wizard, "getpass", lambda _: pytest.fail("unmasked input"))
    assert wizard.configure(console.parent, first=False) == 2
    assert list(console.parent.iterdir()) == [console]


def test_save_failure_and_no_echo_fallback(console, monkeypatch, capsys):
    original = b"OTHER=untouched"
    console.write_bytes(original)

    def deny(*args):
        raise PermissionError(FAKE)

    with monkeypatch.context() as mock:
        mock.setattr(wizard.Path, "write_bytes", deny)
        assert wizard.configure(console.parent, first=False) == 1

    def unsafe(_):
        raise wizard.GetPassWarning(FAKE)

    monkeypatch.setattr(wizard, "getpass", unsafe)
    assert wizard.configure(console.parent, first=True) == 1
    assert "synthetic" not in str(capsys.readouterr())
    assert console.read_bytes() == original
    assert list(console.parent.iterdir()) == [console]


def test_override_environment_in_local_file_only(console, monkeypatch):
    monkeypatch.setenv(NAME, "synthetic-process")
    console.write_bytes(b"OTHER=unchanged")
    assert wizard.configure(console.parent, first=False) == 0
    assert console.read_bytes().startswith(b"OTHER=unchanged\n")
    assert config.read_keys(console.parent)[NAME] == FAKE
    assert config.os.environ[NAME] == "synthetic-process"
