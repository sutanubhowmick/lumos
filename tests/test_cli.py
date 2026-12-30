import pytest

from lumos import agent, cli, launch


@pytest.fixture(autouse=True)
def elsewhere(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "TYPESAFE_API_KEY", "SEC_USER_AGENT"):
        monkeypatch.delenv(name, raising=False)


def test_missing_keys_are_named_one_after_the_other(tmp_path, capsys):
    env = tmp_path / ".env"
    for line, wanted in (
        ("", "SEC_USER_AGENT"),
        ("SEC_USER_AGENT=Someone someone@example.com\n", "ANTHROPIC_API_KEY"),
        ("ANTHROPIC_API_KEY=x\n", "TYPESAFE_API_KEY"),
    ):
        env.write_text((env.read_text() if env.exists() else "") + line)
        assert cli.main(["investigate", "KO"]) == 1
        assert wanted in capsys.readouterr().err
    assert not (tmp_path / "lumos.db").exists()


def test_ctrl_c_is_not_a_crash(monkeypatch, capsys):
    def interrupted(*_, **__):
        raise KeyboardInterrupt
        yield

    monkeypatch.setattr(agent, "run", interrupted)
    assert cli.main(["investigate", "KO"]) == 130
    assert "saved" in capsys.readouterr().err


def test_the_page_can_only_be_reached_from_this_computer(monkeypatch):
    seen = []
    monkeypatch.setattr(launch.subprocess, "run", lambda command, check: seen.extend(command))
    launch.run()
    assert seen[seen.index("--server.address") + 1] == "localhost"
    assert seen[seen.index("--browser.gatherUsageStats") + 1] == "false"
