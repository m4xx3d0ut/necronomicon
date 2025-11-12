from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path.cwd()


def safe_path(rel: str) -> Path:
    p = (REPO_ROOT / rel).resolve()
    if not str(p).startswith(str(REPO_ROOT.resolve())):
        raise ValueError("path escapes repo root")
    return p


def list_tree(rel: str = ".", max_entries: int = 200) -> List[Tuple[str, bool]]:
    base = safe_path(rel)
    items: List[Tuple[str, bool]] = []
    for child in sorted(base.iterdir()):
        if child.name.startswith("."):
            continue
        if len(items) >= max_entries:
            break
        items.append((str((Path(rel) / child.name)), child.is_dir()))
    return items


def read_snippet(rel: str, max_bytes: int = 4000) -> str:
    p = safe_path(rel)
    if not p.exists() or p.is_dir():
        raise FileNotFoundError(rel)
    data = p.read_text(encoding="utf-8", errors="ignore")
    return data[:max_bytes]
