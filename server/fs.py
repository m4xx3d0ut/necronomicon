from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path.cwd().resolve()
REPO_CONFIG_PATH = Path(os.getenv("FILES_REPO_CONFIG", "config/repos.json"))
PROJECTS_ROOT_ENV = os.getenv("FILES_PROJECTS_ROOT", "").strip()
PROJECTS_ROOT = (
    Path(PROJECTS_ROOT_ENV).expanduser().resolve() if PROJECTS_ROOT_ENV else None
)
DISCOVER_ALL = os.getenv("FILES_DISCOVER_ALL_PROJECTS", "0").strip().lower() in {
    "1",
    "true",
    "on",
    "yes",
}


@dataclass(frozen=True)
class RepoChoice:
    label: str
    value: str
    base: Path


def _normalize_repo_entry(label: str | None, raw_path: str) -> RepoChoice:
    raw = Path(raw_path).expanduser()
    base = raw if raw.is_absolute() else (REPO_ROOT / raw)
    base = base.resolve()
    resolved_label = label or (base.name or "repo")
    return RepoChoice(label=resolved_label, value=str(base), base=base)


def _read_repos_config() -> list:
    try:
        raw = json.loads(REPO_CONFIG_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except Exception:
        return []
    if isinstance(raw, dict):
        return list(raw.get("repos", []) or [])
    return list(raw or [])


def get_configured_repo_paths() -> List[Path]:
    paths: List[Path] = []
    for item in _read_repos_config():
        if isinstance(item, str):
            raw = item
            label = None
        elif isinstance(item, dict):
            raw = item.get("path")
            label = item.get("label")
        else:
            continue
        if not raw:
            continue
        try:
            choice = _normalize_repo_entry(label, str(raw))
            paths.append(choice.base)
        except Exception:
            continue
    return paths


def add_repo_to_config(path: str | Path, label: str | None = None) -> bool:
    """Append a repo entry to REPO_CONFIG_PATH if not already present.

    Returns True if the file was modified.
    """
    try:
        base = Path(path).expanduser().resolve()
    except Exception:
        return False
    try:
        raw_text = REPO_CONFIG_PATH.read_text(encoding="utf-8")
        parsed = json.loads(raw_text) if raw_text.strip() else {}
    except FileNotFoundError:
        parsed = {}
    except Exception:
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    repos = parsed.get("repos")
    if not isinstance(repos, list):
        repos = []
    # de-dup by absolute path
    for item in list(repos):
        if isinstance(item, dict) and str(item.get("path")):
            try:
                if Path(str(item["path"]).strip()).expanduser().resolve() == base:
                    return False
            except Exception:
                pass
        elif isinstance(item, str):
            try:
                if Path(item).expanduser().resolve() == base:
                    return False
            except Exception:
                pass
    repos.append({"label": label or (base.name or "repo"), "path": str(base)})
    parsed["repos"] = repos
    REPO_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPO_CONFIG_PATH.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    return True


def _discover_projects(base: Path | None) -> List[RepoChoice]:
    entries: List[RepoChoice] = []
    if not base:
        return entries
    try:
        if not base.exists() or not base.is_dir():
            return entries
        for child in sorted(base.iterdir()):
            if not child.is_dir():
                continue
            if (child / ".git").exists():
                # Only list initialized git repos to keep the UI tidy
                entries.append(
                    RepoChoice(label=child.name or "repo", value=str(child), base=child)
                )
    except Exception:
        return []
    return entries


_REPO_CACHE_TTL_SECONDS = int(os.getenv("FILES_REPO_CHOICES_TTL_SECONDS", "10"))
_repo_cache: dict[str, object] = {"ts": 0.0, "choices": [], "roots": set()}


def _load_repo_choices() -> tuple[List[RepoChoice], set[Path]]:
    entries: List[RepoChoice] = []
    seen: set[Path] = set()

    # Configured repos
    for item in _read_repos_config():
        if isinstance(item, str):
            path = item
            label = None
        elif isinstance(item, dict):
            path = item.get("path")  # type: ignore[assignment]
            label = item.get("label")  # type: ignore[assignment]
        else:
            continue
        if not path:
            continue
        try:
            choice = _normalize_repo_entry(label, path)
        except Exception:
            continue
        if choice.base in seen:
            continue
        entries.append(choice)
        seen.add(choice.base)

    # Discovered projects under a top-level projects root (env-controlled)
    if DISCOVER_ALL:
        for choice in _discover_projects(PROJECTS_ROOT):
            if choice.base in seen:
                continue
            entries.append(choice)
            seen.add(choice.base)

    # Ensure current repo root always exists as a fallback choice
    if REPO_ROOT not in seen:
        entries.insert(
            0,
            RepoChoice(
                label=REPO_ROOT.name or "current", value=str(REPO_ROOT), base=REPO_ROOT
            ),
        )
        seen.add(REPO_ROOT)

    # Allowed roots include each explicit entry plus the projects root itself
    allowed_roots: set[Path] = set(seen)
    if PROJECTS_ROOT:
        allowed_roots.add(PROJECTS_ROOT)
    return entries, allowed_roots


def _get_repos_state() -> tuple[List[RepoChoice], set[Path]]:
    now = time.time()
    ts = float(_repo_cache.get("ts", 0.0))
    if _REPO_CACHE_TTL_SECONDS <= 0 or (now - ts) > _REPO_CACHE_TTL_SECONDS:
        choices, roots = _load_repo_choices()
        _repo_cache["ts"] = now
        _repo_cache["choices"] = choices
        _repo_cache["roots"] = roots
    return _repo_cache["choices"], _repo_cache["roots"]  # type: ignore[return-value]


FILE_INDEX_MAX_FILES = int(os.getenv("FILE_INDEX_MAX_FILES", "4000"))
FILE_INDEX_TTL_SECONDS = int(os.getenv("FILE_INDEX_TTL_SECONDS", "30"))
_INDEX_EXCLUDE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".direnv",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
}
_repo_index_cache: Dict[Path, Dict[str, Any]] = {}


def get_repo_choices() -> List[dict[str, str]]:
    """Return repo choices for the Files dropdown.

    Always display the project directory name to the user, regardless of any
    custom label stored in configuration. This keeps the Files selector aligned
    with the requirement to show folder names like "nm-test-0" rather than
    agent labels.
    """
    choices, _roots = _get_repos_state()
    out: List[dict[str, str]] = []
    for choice in choices:
        # Prefer the actual directory name for display
        try:
            name = choice.base.name or choice.label or choice.value
        except Exception:
            name = choice.label or choice.value
        out.append({"label": name, "value": choice.value})
    return out


def get_repo_choice_for_value(value: str | Path) -> RepoChoice | None:
    try:
        resolved = Path(value).expanduser().resolve()
    except Exception:
        return None
    choices, _roots = _get_repos_state()
    for choice in choices:
        if resolved == choice.base:
            return choice
    return None


def _root_for(path: Path) -> Path | None:
    _choices, allowed_roots = _get_repos_state()
    matches = [root for root in allowed_roots if _is_within(path, root)]
    if not matches:
        return None
    # Pick the most specific (deepest) root so repo-relative paths do not
    # include the project name when a broader projects root is also allowed.
    return max(matches, key=lambda p: len(p.parts))


def display_repo_path(value: str | Path) -> str:
    try:
        path = Path(value).expanduser().resolve()
    except Exception:
        return str(value)
    root = _root_for(path)
    if not root:
        return str(value)
    try:
        rel = path.relative_to(root)
    except Exception:
        return str(value)
    rel_str = str(rel)
    if not rel_str or rel_str == ".":
        return "."
    return rel_str


def _should_skip_dir(name: str) -> bool:
    return name.lower() in _INDEX_EXCLUDE_DIRS


def _scan_repo_files(base: Path) -> tuple[list[str], int, bool]:
    limit = FILE_INDEX_MAX_FILES if FILE_INDEX_MAX_FILES > 0 else None
    files: list[str] = []
    truncated = False
    for root, dirs, filenames in os.walk(base):
        rel_root = Path(root).relative_to(base) if root != str(base) else Path(".")
        dirs[:] = sorted([d for d in dirs if not _should_skip_dir(d)])
        filenames = sorted(filenames)
        for fname in filenames:
            if limit is not None and len(files) >= limit:
                truncated = True
                break
            rel_path = (rel_root / fname) if rel_root != Path(".") else Path(fname)
            files.append(rel_path.as_posix())
        if truncated:
            break
    return files, len(files), truncated


def get_repo_index(
    base: str | Path, *, force: bool = False
) -> tuple[list[str], int, bool]:
    resolved = Path(base).expanduser().resolve()
    cache = _repo_index_cache.get(resolved)
    ttl = max(0, FILE_INDEX_TTL_SECONDS)
    if cache and not force:
        if ttl == 0 or (time.time() - cache.get("ts", 0)) <= ttl:
            return cache["files"], cache["total"], cache["truncated"]
    files, total, truncated = _scan_repo_files(resolved)
    _repo_index_cache[resolved] = {
        "files": files,
        "total": total,
        "truncated": truncated,
        "ts": time.time(),
    }
    return files, total, truncated


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def safe_path(rel: str) -> Path:
    value = (rel or ".").strip()
    candidate = Path(value)
    resolved = (
        candidate.resolve()
        if candidate.is_absolute()
        else (REPO_ROOT / candidate).resolve()
    )
    if _root_for(resolved):
        return resolved
    raise ValueError("path escapes allowed roots")


def list_tree(
    rel: str = ".", max_entries: int = 200, show_hidden: bool = False
) -> List[Tuple[str, bool]]:
    base = safe_path(rel)
    items: List[Tuple[str, bool]] = []
    try:
        children = sorted(base.iterdir())
    except FileNotFoundError:
        return items
    display_root = rel or "."
    for child in children:
        if (not show_hidden) and child.name.startswith("."):
            continue
        if len(items) >= max_entries:
            break
        items.append((str((Path(display_root) / child.name)), child.is_dir()))
    return items


def read_snippet(rel: str, max_bytes: int = 4000) -> tuple[str, bool]:
    p = safe_path(rel)
    if not p.exists() or p.is_dir():
        raise FileNotFoundError(rel)
    data = p.read_text(encoding="utf-8", errors="ignore")
    truncated = len(data) > max_bytes
    return data[:max_bytes], truncated
