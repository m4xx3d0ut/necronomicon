from importlib import reload
from pathlib import Path


def test_init_agents_md_dev(monkeypatch, tmp_path):
    db_file = tmp_path / "data.db"
    monkeypatch.setenv("DB_PATH", str(db_file))

    import server.db as db

    reload(db)
    db.init_db()

    # Create a DEV agent rooted at a temp folder
    dev_root = tmp_path / "devproj"
    dev_root.mkdir()
    room = db.add_agent(kind="dev", room="dev", label="DEV Test", path=str(dev_root))

    import server.app as app

    reload(app)

    path, created, msg = app.create_agents_md_for_room(room)
    assert created, msg
    assert path is not None
    assert path.name == "AGENTS.md"
    assert Path(path).exists()
    content = Path(path).read_text(encoding="utf-8")
    assert "# AGENTS.md" in content


def test_init_agents_md_pm_custom_room(monkeypatch, tmp_path):
    db_file = tmp_path / "data2.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("PM_WORKDIRS", str(tmp_path / "pm_ws"))

    import server.db as db

    reload(db)
    db.init_db()

    # Add a dedicated PM room so we don't rely on global default
    pm_ws = tmp_path / "pm_ws" / "pm2"
    pm_ws.mkdir(parents=True)
    room = db.add_agent(kind="pm", room="pm2", label="PM Test", path=str(pm_ws))

    import server.app as app

    reload(app)

    path, created, msg = app.create_agents_md_for_room(room, target="pm")
    assert created, msg
    assert path is not None
    assert path.name == "AGENTS.md"
    assert Path(path).exists()
    content = Path(path).read_text(encoding="utf-8")
    assert "# AGENTS.md" in content
