"""The command line entry point: .env reading and argument handling. No network, no API key."""

import os

import pytest

from domain_signals import cli


def test_load_env_file_reads_values_and_skips_comments(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        '# comment\n\nGEMINI_API_KEY="abc"\nGEMINI_MODEL=flash\nnot a pair\n', encoding="utf-8"
    )
    # setenv first so monkeypatch remembers these keys and removes them after the test.
    for key in ("GEMINI_API_KEY", "GEMINI_MODEL"):
        monkeypatch.setenv(key, "x")
        monkeypatch.delenv(key)

    cli.load_env_file(env)

    assert os.environ["GEMINI_API_KEY"] == "abc"
    assert os.environ["GEMINI_MODEL"] == "flash"


def test_load_env_file_keeps_existing_environment(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("GEMINI_MODEL=from-file\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_MODEL", "from-shell")

    cli.load_env_file(env)

    assert os.environ["GEMINI_MODEL"] == "from-shell"


def test_load_env_file_missing_file_is_fine(tmp_path):
    cli.load_env_file(tmp_path / "nope.env")  # must not raise


def test_no_argument_starts_the_api(monkeypatch):
    called = []
    monkeypatch.setattr("sys.argv", ["domain-signals"])
    monkeypatch.setattr("domain_signals.app.run", lambda: called.append(True))

    cli.main()

    assert called == [True]


def test_invalid_domain_exits_with_message(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.setattr("sys.argv", ["domain-signals", "not a domain!"])

    with pytest.raises(SystemExit) as exc:
        cli.main()

    assert "Invalid domain" in str(exc.value)
