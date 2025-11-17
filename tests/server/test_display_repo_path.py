from importlib import reload


def test_display_repo_path_uses_repo_root(monkeypatch, tmp_path):
    projects_root = tmp_path / "projects"
    repo_root = projects_root / "alpha"
    file_path = repo_root / "README.md"

    file_path.parent.mkdir(parents=True)
    file_path.write_text("ok", encoding="utf-8")

    import server.fs as fs

    reload(fs)

    def fake_get_repos_state():
        # projects_root is broader; repo_root is the concrete repo selection
        return [], [projects_root.resolve(), repo_root.resolve()]

    monkeypatch.setattr(fs, "_get_repos_state", fake_get_repos_state)

    assert fs.display_repo_path(file_path) == "README.md"
