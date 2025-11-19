from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class SpecTask:
    seq: int
    title: str
    detail: str
    path: str
    depends_on_labels: List[str] = field(default_factory=list)


@dataclass
class SpecBlock:
    label: str
    title: str
    repo_hint: Optional[str]
    depends_on_labels: List[str]
    tasks: List[SpecTask]


class RunSpecError(ValueError):
    pass


_HEADING_RE = re.compile(r"^(#+)\s+(.*)$")
_REPO_HINT_RE = re.compile(r"[\[\(]\s*repo\s*=\s*([^\]\)]+)[\]\)]", re.I)
_DEPENDS_RE = re.compile(r"^\s*depends\s*:\s*(.+)$", re.I)


def _parse_block_header(line: str) -> tuple[str, str, Optional[str]]:
    # Expect "# LABEL: Title [repo=path]"
    m = _HEADING_RE.match(line)
    if not m or len(m.group(1)) != 1:
        raise RunSpecError("Block must start with a level-1 heading '# LABEL: Title'")
    text = m.group(2).strip()
    repo_hint = None
    repo_m = _REPO_HINT_RE.search(text)
    if repo_m:
        repo_hint = repo_m.group(1).strip()
        text = _REPO_HINT_RE.sub("", text).strip()
    if ":" in text:
        label, title = text.split(":", 1)
    else:
        label, title = text, ""
    label = label.strip()
    title = title.strip() or label
    return label, title, repo_hint


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "task"


def _finalize_task(tasks: list[SpecTask], current: dict, block_label: str) -> None:
    if not current:
        return
    title = current.get("title") or "Untitled"
    detail_lines = [ln.rstrip() for ln in current.get("detail", [])]
    detail = "\n".join(detail_lines).strip() or title
    path_parts = [block_label]
    path_parts.extend([part for part in current.get("path_parts", []) if part])
    path = "/".join(path_parts)
    seq = len(tasks) + 1
    tasks.append(
        SpecTask(
            seq=seq,
            title=title,
            detail=detail,
            path=path,
            depends_on_labels=list(current.get("depends_on", [])),
        )
    )


def _parse_block_tasks(
    lines: list[str], block_label: str
) -> tuple[list[SpecTask], list[str]]:
    tasks: list[SpecTask] = []
    depends_on_labels: list[str] = []
    current: dict = {}
    heading_stack: list[str] = []
    for raw_line in lines:
        line = raw_line.rstrip()
        dep = _DEPENDS_RE.match(line)
        if dep and not tasks:
            labels = [p.strip() for p in dep.group(1).split(",") if p.strip()]
            depends_on_labels.extend(labels)
            continue
        m = _HEADING_RE.match(line)
        if not m:
            # Ignore preamble text before the first task heading so we don't
            # emit a bogus "Untitled" task.
            if current.get("title"):
                current.setdefault("detail", []).append(line)
            continue
        level = len(m.group(1))
        text = m.group(2).strip()
        if level == 1:
            # new block header should not appear here
            continue
        # Flush previous task
        _finalize_task(tasks, current, block_label)
        # Update heading stack for path
        if level == 2:
            heading_stack = [text]
        elif level == 3:
            if len(heading_stack) >= 1:
                heading_stack = heading_stack[:1] + [text]
            else:
                heading_stack = [text]
        else:
            # level >=4, keep last two ancestors
            while len(heading_stack) > level - 2:
                heading_stack.pop()
            heading_stack.append(text)
        current = {
            "title": text,
            "detail": [],
            "path_parts": [*heading_stack],
            "depends_on": [],
        }
    _finalize_task(tasks, current, block_label)
    if not tasks:
        # fallback: single task using block label
        tasks.append(
            SpecTask(
                seq=1,
                title=block_label,
                detail="\n".join([line.strip() for line in lines]).strip()
                or block_label,
                path=block_label,
                depends_on_labels=depends_on_labels,
            )
        )
    return tasks, depends_on_labels


def parse_run_spec(md: str) -> list[SpecBlock]:
    """Parse a multi-agent Run Spec markdown document.

    Expected shape:
    - Blocks delimited by a line that is exactly '---'.
    - Each block starts with a level-1 heading '# LABEL: Title [repo=...]'.
    - Nested headings (##/###/####) become tasks; text under a heading is the
      task detail. If no subheadings exist, the whole block becomes one task.
    - Final block must be labeled INTEG TEST/INTEGRATION TEST.
    """

    raw_blocks = re.split(r"^---+$", md, flags=re.MULTILINE)
    blocks: list[SpecBlock] = []
    for idx, chunk in enumerate(raw_blocks):
        lines = [line for line in chunk.splitlines() if line.strip()]
        if not lines:
            continue
        try:
            label, title, repo_hint = _parse_block_header(lines[0])
        except RunSpecError as exc:
            raise RunSpecError(f"Block {idx+1}: {exc}") from exc
        body_lines = lines[1:]
        tasks, depends_on_labels = _parse_block_tasks(body_lines, label)
        blocks.append(
            SpecBlock(
                label=label,
                title=title,
                repo_hint=repo_hint,
                depends_on_labels=depends_on_labels,
                tasks=tasks,
            )
        )

    if not blocks:
        raise RunSpecError("No blocks found in Run Spec")

    last = blocks[-1]
    last_label = (last.label or "").strip().lower()
    last_title = (last.title or "").strip().lower()
    is_integration = last_label.startswith("integ") or (
        last_label == "pm" and last_title.startswith("integ")
    )
    if not is_integration:
        raise RunSpecError(
            "Final block must be '# INTEG TEST', '# INTEGRATION TEST', or "
            "'# PM: INTEG TEST'"
        )
    return blocks


def serialize_blocks(blocks: list[SpecBlock]) -> list[dict]:
    return [
        {
            "label": b.label,
            "title": b.title,
            "repo_hint": b.repo_hint,
            "depends_on_labels": b.depends_on_labels,
            "tasks": [
                {
                    "seq": t.seq,
                    "title": t.title,
                    "detail": t.detail,
                    "path": t.path,
                    "depends_on_labels": t.depends_on_labels,
                }
                for t in b.tasks
            ],
        }
        for b in blocks
    ]


def preview_json(md: str) -> str:
    blocks = parse_run_spec(md)
    return json.dumps({"blocks": serialize_blocks(blocks)}, ensure_ascii=False)
