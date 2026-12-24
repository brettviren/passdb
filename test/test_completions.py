import subprocess

import pytest
from click.shell_completion import ShellComplete
from click.testing import CliRunner

from passdb.cli import cli


def test_completions_command(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "conf"))
    run = CliRunner().invoke

    res = run(cli, ["completions", "-s", "bash"])
    assert res.exit_code == 0, res.output
    assert "_PASSDB_COMPLETE=bash_complete" in res.output

    out = tmp_path / "x" / "_passdb"
    assert run(cli, ["completions", "-s", "zsh", "-o", str(out)]).exit_code == 0
    assert out.read_text().startswith("#compdef passdb")
    res = run(cli, ["completions", "-s", "zsh", "-o", str(out)])
    assert res.exit_code != 0 and "--force" in res.output
    assert run(cli, ["completions", "-s", "zsh", "-o", str(out), "-f"]).exit_code == 0

    res = run(cli, ["completions", "-s", "fish", "-i"])
    path = tmp_path / "conf" / "fish" / "completions" / "passdb.fish"
    assert res.exit_code == 0 and res.output.strip() == str(path)
    assert "fish_complete" in path.read_text()
    assert run(cli, ["completions", "-s", "fish", "-i"]).exit_code != 0

    res = run(cli, ["completions", "-s", "bash", "-i"])
    assert res.output.strip() == str(tmp_path / "data" / "bash-completion" / "completions" / "passdb")
    assert run(cli, ["completions", "-s", "zsh", "-i"]).exit_code != 0
    assert run(cli, ["completions", "-s", "bash", "-i", "-o", str(out)]).exit_code != 0


def test_completion_lists_completions():
    env = {"_PASSDB_COMPLETE": "bash_complete", "COMP_WORDS": "passdb comp", "COMP_CWORD": "1"}
    res = CliRunner().invoke(cli, [], prog_name="passdb", env=env)
    assert "plain,completions" in res.output


def complete(args, incomplete=""):
    return [i.value for i in ShellComplete(cli, {}, "passdb", "").get_completions(args, incomplete)]


@pytest.fixture
def store(tmp_path, monkeypatch):
    def no_run(*args, **kwds):
        raise AssertionError("completion must not run pass or gpg")
    monkeypatch.setattr(subprocess, "Popen", no_run)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PASSWORD_STORE_DIR", raising=False)
    return tmp_path / ".password-store"


def fill(store, *names):
    for name in names:
        path = store / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not really encrypted")


def test_complete_entry(store):
    fill(store, ".gpg-id", ".git/x.gpg", "top.gpg", "com/example/a.gpg", "com/example/b.gpg",
         "com/other.gpg", "com/README", "com/with space.gpg", "org/c.gpg")
    everything = ["top", "com/other", "com/example/a", "com/example/b", "org/c"]
    assert complete(["key", "url"]) == everything
    assert complete(["exec", "client"]) == everything
    assert complete(["shell", "-s", "bash"]) == everything
    assert complete(["audit"]) == everything
    assert complete(["shell"], "co") == ["com/other", "com/example/a", "com/example/b"]
    assert complete(["shell"], "com/example/") == ["com/example/a", "com/example/b"]
    assert complete(["shell"], "com/example/b") == ["com/example/b"]
    assert complete(["shell"], "../") == complete(["shell"], "/") == []
    # These need a decrypted entry to know.
    assert complete(["key"]) == complete(["exec"]) == complete(["shell", "-k"]) == []


def test_complete_entry_store_dir(store, tmp_path, monkeypatch):
    fill(store, "default.gpg")
    fill(tmp_path / "other", *(f"many/{n}.gpg" for n in range(300)))
    monkeypatch.setenv("PASSWORD_STORE_DIR", str(tmp_path / "other"))
    assert len(complete(["shell"])) == 200
    assert complete(["shell"], "many/299") == ["many/299"]


def test_complete_entry_no_store(store):
    assert complete(["shell"]) == []
    assert not store.exists()
