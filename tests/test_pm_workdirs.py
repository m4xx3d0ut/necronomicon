import uuid
from pathlib import Path

from server import db as dbmod


def test_default_pm_workspace_created(tmp_path, monkeypatch):
    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pm-zones"))
    dbmod.init_db()
    dbmod.clear_history("pm")
    dbmod.ensure_default_agents()
    agent = dbmod.get_agent("pm")
    assert agent["path"], "PM workspace path not assigned"
    workdir = Path(agent["path"])
    assert workdir.exists()
    assert (workdir / ".git").exists()


def test_additional_pm_agent_gets_unique_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pm-zones"))
    dbmod.init_db()
    room = f"pm_{uuid.uuid4().hex[:6]}"
    created = dbmod.add_agent(kind="pm", room=room, label="Ops PM")
    assert created == room
    agent = dbmod.get_agent(room)
    workdir = Path(agent["path"])
    assert workdir.parent == (tmp_path / "pm-zones").resolve()
    assert workdir.name.startswith("ops-pm-") or workdir.name.startswith(f"{room}-")
