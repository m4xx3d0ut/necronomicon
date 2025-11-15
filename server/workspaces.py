from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .fs import REPO_ROOT

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _pm_root() -> Path:
    raw = (os.getenv("PM_WORKDIRS", "local_pm_workdirs") or "local_pm_workdirs").strip()
    base = Path(raw)
    if not base.is_absolute():
        base = REPO_ROOT / base
    base = base.resolve()
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_pm_root() -> Path:
    """Return the absolute PM workdir root, ensuring it exists."""

    return _pm_root()


def _slugify(value: str) -> str:
    text = (value or "pm").lower().strip()
    text = _SLUG_RE.sub("-", text).strip("-") or "pm"
    return text[:64] or "pm"


def slugify_workspace_name(value: str) -> str:
    """Public helper for generating filesystem-safe workspace names."""

    return _slugify(value)


def _ensure_git_repo(path: Path) -> None:
    git_dir = path / ".git"
    if git_dir.exists():
        return
    cmd = ["git", "init", "-b", "main"]
    try:
        subprocess.run(
            cmd,
            cwd=path,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        subprocess.run(
            ["git", "init"],
            cwd=path,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _normalize_existing(path_str: str, root: Path) -> Path:
    candidate = Path(path_str)
    if not candidate.is_absolute():
        candidate = (root / candidate).resolve()
    else:
        candidate = candidate.resolve()
    if not str(candidate).startswith(str(root)):
        raise ValueError("PM workspace must live under PM_WORKDIRS root")
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def ensure_pm_workspace(
    room: str,
    label: Optional[str] = None,
    current_path: Optional[str] = None,
) -> str:
    root = _pm_root()
    if current_path:
        path = _normalize_existing(current_path, root)
    else:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        if room == "pm":
            folder = "default"
        else:
            folder = f"{slugify_workspace_name(label or room)}-{timestamp}"
        path = (root / folder).resolve()
        path.mkdir(parents=True, exist_ok=True)
    _ensure_git_repo(path)
    return str(path)


def link_repo_into_workspace(
    workspace: Path | str,
    repo_root: Path | str,
    alias: Optional[str] = None,
) -> Path:
    """Expose `repo_root` inside `workspace` via a deterministic symlink."""

    workspace_path = Path(workspace).expanduser().resolve()
    repo_path = Path(repo_root).expanduser().resolve()
    repos_dir = workspace_path / "repos"
    repos_dir.mkdir(parents=True, exist_ok=True)
    base_alias = slugify_workspace_name(alias or repo_path.name or "repo")
    if not base_alias:
        base_alias = "repo"

    def _points_to_target(candidate: Path) -> bool:
        try:
            return candidate.resolve() == repo_path
        except FileNotFoundError:
            return False

    candidate = repos_dir / base_alias
    suffix = 2
    while candidate.exists() and not _points_to_target(candidate):
        if candidate.is_symlink() or candidate.is_file():
            try:
                candidate.unlink()
            except OSError:
                pass
            break
        if candidate.is_dir():
            try:
                next(candidate.iterdir())
            except StopIteration:
                candidate.rmdir()
                break
        candidate = repos_dir / f"{base_alias}-{suffix}"
        suffix += 1

    if not candidate.exists():
        candidate.symlink_to(repo_path, target_is_directory=True)
    return candidate
