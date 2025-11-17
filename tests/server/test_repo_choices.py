import json
from pathlib import Path


def write_repos_json(tmp_path: Path, entries):
    cfg = tmp_path / "repos.json"
    cfg.write_text(json.dumps({"repos": entries}, indent=2), encoding="utf-8")
    return cfg


def make_git(dir_: Path):
    (dir_ / ".git").mkdir(parents=True, exist_ok=True)


def test_files_choices_config_only(monkeypatch, tmp_path):
    proj = tmp_path / "projects"
    proj.mkdir()
    # two repos in projects root
    r1 = proj / "a"
    r1.mkdir()
    make_git(r1)
    r2 = proj / "b"
    r2.mkdir()
    make_git(r2)
    # only r1 is in config
    cfg = write_repos_json(
        tmp_path,
        [
            {"label": "a", "path": str(r1)},
        ],
    )
    monkeypatch.setenv("FILES_REPO_CONFIG", str(cfg))
    monkeypatch.setenv("FILES_PROJECTS_ROOT", str(proj))
    monkeypatch.setenv("FILES_DISCOVER_ALL_PROJECTS", "0")

    # Import after env vars are set
    from importlib import reload

    import server.fs as fs

    reload(fs)

    choices = fs.get_repo_choices()
    values = {c["value"] for c in choices}
    assert str(r1.resolve()) in values
    assert (
        str(r2.resolve()) not in values
    ), "discovery disabled; r2 should not be listed"


def test_files_choices_discover_enabled(monkeypatch, tmp_path):
    proj = tmp_path / "projects"
    proj.mkdir()
    r1 = proj / "a"
    r1.mkdir()
    make_git(r1)
    r2 = proj / "b"
    r2.mkdir()
    make_git(r2)
    cfg = write_repos_json(tmp_path, [])
    monkeypatch.setenv("FILES_REPO_CONFIG", str(cfg))
    monkeypatch.setenv("FILES_PROJECTS_ROOT", str(proj))
    monkeypatch.setenv("FILES_DISCOVER_ALL_PROJECTS", "1")

    from importlib import reload

    import server.fs as fs

    reload(fs)

    choices = fs.get_repo_choices()
    values = {c["value"] for c in choices}
    assert str(r1.resolve()) in values
    assert str(r2.resolve()) in values


def test_add_repo_to_config(monkeypatch, tmp_path):
    proj = tmp_path / "projects"
    proj.mkdir()
    r = proj / "new"
    r.mkdir()
    make_git(r)
    cfg = write_repos_json(tmp_path, [])
    monkeypatch.setenv("FILES_REPO_CONFIG", str(cfg))
    monkeypatch.setenv("FILES_PROJECTS_ROOT", str(proj))
    monkeypatch.setenv("FILES_DISCOVER_ALL_PROJECTS", "0")

    from importlib import reload

    import server.fs as fs

    reload(fs)

    # Add to config
    ok = fs.add_repo_to_config(r)
    assert ok
    # choices should include the new repo now even with discovery off
    choices = fs.get_repo_choices()
    values = {c["value"] for c in choices}
    assert str(r.resolve()) in values
