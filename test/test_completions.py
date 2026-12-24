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
