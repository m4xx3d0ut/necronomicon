from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path.cwd().resolve()
REPO_CONFIG_PATH = Path(os.getenv("FILES_REPO_CONFIG", "config/repos.json"))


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


def _load_repo_choices() -> List[RepoChoice]:
    entries: List[RepoChoice] = []
    try:
        raw = json.loads(REPO_CONFIG_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = []
    except Exception:
        raw = []
    if isinstance(raw, dict):
        raw_list = raw.get("repos", [])
    else:
        raw_list = raw
    seen: set[Path] = set()
    for item in raw_list:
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
    # Ensure current repo root always exists as a fallback
    if REPO_ROOT not in seen:
        entries.insert(
            0,
            RepoChoice(
                label=REPO_ROOT.name or "current", value=str(REPO_ROOT), base=REPO_ROOT
            ),
        )
        seen.add(REPO_ROOT)
    return entries


_REPO_CHOICES = _load_repo_choices()
_ALLOWED_ROOTS = {choice.base for choice in _REPO_CHOICES}


def get_repo_choices() -> List[dict[str, str]]:
    return [{"label": choice.label, "value": choice.value} for choice in _REPO_CHOICES]


def _root_for(path: Path) -> Path | None:
    for root in _ALLOWED_ROOTS:
        if _is_within(path, root):
            return root
    return None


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


def list_tree(rel: str = ".", max_entries: int = 200) -> List[Tuple[str, bool]]:
    base = safe_path(rel)
    items: List[Tuple[str, bool]] = []
    try:
        children = sorted(base.iterdir())
    except FileNotFoundError:
        return items
    display_root = rel or "."
    for child in children:
        if child.name.startswith("."):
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
