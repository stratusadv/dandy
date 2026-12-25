from dandy_ide.domain.agent import ConnectionStatus
from dandy_ide.infrastructure.connection_monitor import (
    DefaultConnectionMonitor,
    _effective_env,
)


def test_effective_env_reads_user_config_and_respects_precedence(tmp_path, monkeypatch):
    xdg_config = tmp_path / "xdg"
    user_env = xdg_config / "dandy" / ".env"
    user_env.parent.mkdir(parents=True)
    user_env.write_text(
        "AI_API_HOST=https://user.example.com\n"
        "AI_API_KEY=user-key\n"
        "LLM_DEFAULT_MODEL=user-model\n",
        encoding="utf-8",
    )

    project_dir = tmp_path / "project"
    project_dir.mkdir()
    (project_dir / "development.env").write_text(
        "AI_API_HOST=https://project.example.com\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_config))
    monkeypatch.delenv("AI_API_HOST", raising=False)
    monkeypatch.delenv("AI_API_KEY", raising=False)
    monkeypatch.setenv("LLM_DEFAULT_MODEL", "process-model")

    env = _effective_env(str(project_dir))
    assert env["AI_API_HOST"] == "https://project.example.com"
    assert env["AI_API_KEY"] == "user-key"
    assert env["LLM_DEFAULT_MODEL"] == "process-model"

    info = DefaultConnectionMonitor(probe_network=False).check(str(project_dir))
    assert info.status is ConnectionStatus.CONNECTED
    assert info.host == "https://project.example.com"
