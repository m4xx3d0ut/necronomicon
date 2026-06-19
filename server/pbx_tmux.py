from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import time
from typing import Any, Mapping, Sequence


TMUX_PANE_FORMAT = "\t".join(
    [
        "#{session_name}",
        "#{window_index}",
        "#{pane_index}",
        "#{pane_id}",
        "#{pane_active}",
        "#{pane_current_command}",
        "#{pane_title}",
        "#{pane_current_path}",
        "#{pane_width}",
        "#{pane_height}",
        "#{history_size}",
        "#{window_name}",
    ]
)
TMUX_PANE_RE = re.compile(r"^(%[0-9]+|[A-Za-z0-9_.:-]+)$")
FALSE_ENV_VALUES = {"0", "false", "no", "off", "n", "disabled", ""}
DEFAULT_SUBMIT_DELAY_SECONDS = 0.08
SAFE_DIRECT_KEYS = {"escape": "Escape", "ctrl-c": "C-c", "c-c": "C-c"}


@dataclass(frozen=True)
class TmuxPane:
    session_name: str
    window_index: str
    pane_index: str
    pane_id: str
    active: bool
    current_command: str
    title: str
    cwd: str
    width: int
    height: int
    history_size: int
    window_name: str = ""

    @property
    def target_label(self) -> str:
        return f"{self.session_name}:{self.window_index}.{self.pane_index}"

    def browser_dict(self, *, score: int | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {
            "session_name": self.session_name,
            "window_index": self.window_index,
            "pane_index": self.pane_index,
            "pane_id": self.pane_id,
            "active": self.active,
            "current_command": self.current_command,
            "title": self.title,
            "cwd": self.cwd,
            "width": self.width,
            "height": self.height,
            "history_size": self.history_size,
            "window_name": self.window_name,
            "target_label": self.target_label,
        }
        if score is not None:
            data["score"] = score
        return data


@dataclass
class PaneControlState:
    selected_pane_id: str | None = None
    direct_enabled: bool | None = None


@dataclass
class CaptureLiveness:
    text: str = ""
    last_changed_at: float = 0.0
    last_seen_at: float = 0.0
    pane_id: str = ""


def _int_or_zero(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        return 0


def _fixture_data() -> dict[str, Any] | None:
    raw = os.getenv("PBX_TMUX_FIXTURE_JSON")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _fixture_pane(item: Mapping[str, Any]) -> TmuxPane:
    pane_id = str(item.get("pane_id") or "%1")
    return TmuxPane(
        session_name=str(item.get("session_name") or "agent-pbx"),
        window_index=str(item.get("window_index") or "0"),
        pane_index=str(item.get("pane_index") or pane_id.strip("%") or "0"),
        pane_id=pane_id,
        active=bool(item.get("active", True)),
        current_command=str(item.get("current_command") or "codex"),
        title=str(item.get("title") or ""),
        cwd=str(item.get("cwd") or ""),
        width=int(item.get("width") or 120),
        height=int(item.get("height") or 40),
        history_size=int(item.get("history_size") or 500),
        window_name=str(item.get("window_name") or ""),
    )


def parse_pane_line(line: str) -> TmuxPane | None:
    parts = line.rstrip("\n").split("\t")
    if len(parts) not in {11, 12}:
        return None
    return TmuxPane(
        session_name=parts[0],
        window_index=parts[1],
        pane_index=parts[2],
        pane_id=parts[3],
        active=parts[4] == "1",
        current_command=parts[5],
        title=parts[6],
        cwd=parts[7],
        width=_int_or_zero(parts[8]),
        height=_int_or_zero(parts[9]),
        history_size=_int_or_zero(parts[10]),
        window_name=parts[11] if len(parts) == 12 else "",
    )


def list_panes(tmux_bin: str = "tmux") -> list[TmuxPane]:
    fixture = _fixture_data()
    if fixture is not None:
        panes = fixture.get("panes") if isinstance(fixture.get("panes"), list) else []
        return [_fixture_pane(item) for item in panes if isinstance(item, dict)]
    result = subprocess.run(
        [tmux_bin, "list-panes", "-a", "-F", TMUX_PANE_FORMAT],
        capture_output=True,
        check=True,
        text=True,
    )
    panes: list[TmuxPane] = []
    for line in result.stdout.splitlines():
        pane = parse_pane_line(line)
        if pane is not None:
            panes.append(pane)
    return panes


def capture_start_arg(lines: int) -> str:
    return "0" if lines <= 0 else f"-{lines}"


def capture_pane(
    target: str,
    *,
    lines: int = 0,
    tmux_bin: str = "tmux",
    join_wrapped: bool = True,
    alternate_screen: bool = False,
    copy_mode: bool = False,
    preserve_trailing_spaces: bool = False,
) -> str:
    if not TMUX_PANE_RE.match(target):
        raise ValueError("invalid tmux pane id")
    fixture = _fixture_data()
    if fixture is not None:
        captures = fixture.get("captures")
        if isinstance(captures, dict):
            return str(captures.get(target) or "")
        return ""
    args = [tmux_bin, "capture-pane", "-p"]
    if join_wrapped:
        args.append("-J")
    if alternate_screen:
        args.append("-a")
    if copy_mode:
        args.append("-M")
    if preserve_trailing_spaces:
        args.append("-N")
    args.extend(["-S", capture_start_arg(int(lines)), "-t", target])
    result = subprocess.run(args, capture_output=True, check=True, text=True)
    return result.stdout.rstrip("\n")


def _env_flag(name: str) -> bool | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    return raw.strip().lower() not in FALSE_ENV_VALUES


def bracketed_paste_enabled() -> bool:
    value = _env_flag("PBX_WEB_TMUX_BRACKETED_PASTE")
    if value is not None:
        return value
    value = _env_flag("AGENT_PBX_TUI_TMUX_BRACKETED_PASTE")
    return True if value is None else value


def submit_delay_seconds() -> float:
    raw = os.getenv("PBX_WEB_TMUX_SUBMIT_DELAY_SECONDS")
    if raw is None:
        raw = os.getenv("AGENT_PBX_TUI_TMUX_SUBMIT_DELAY_SECONDS")
    if raw is None:
        return DEFAULT_SUBMIT_DELAY_SECONDS
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DEFAULT_SUBMIT_DELAY_SECONDS


def send_text(
    target: str,
    text: str,
    *,
    tmux_bin: str = "tmux",
    bracketed_paste: bool | None = None,
    submit: bool = True,
) -> None:
    if not TMUX_PANE_RE.match(target):
        raise ValueError("invalid tmux pane id")
    if _fixture_data() is not None:
        return
    buffer_name = f"necronomicon-pbx-{os.getpid()}"
    subprocess.run(
        [tmux_bin, "load-buffer", "-b", buffer_name, "-"],
        input=text,
        check=True,
        text=True,
    )
    paste_cmd = [tmux_bin, "paste-buffer"]
    use_bracketed = (
        bracketed_paste if bracketed_paste is not None else bracketed_paste_enabled()
    )
    if use_bracketed:
        paste_cmd.append("-p")
    paste_cmd.extend(["-d", "-b", buffer_name, "-t", target])
    subprocess.run(paste_cmd, check=True, text=True)
    if submit:
        delay = submit_delay_seconds()
        if delay > 0:
            time.sleep(delay)
        subprocess.run([tmux_bin, "send-keys", "-t", target, "C-m"], check=True)


def send_key(target: str, key: str, *, tmux_bin: str = "tmux") -> str:
    if not TMUX_PANE_RE.match(target):
        raise ValueError("invalid tmux pane id")
    resolved = SAFE_DIRECT_KEYS.get(key.strip().lower())
    if not resolved:
        raise ValueError("unsupported direct tmux key")
    if _fixture_data() is not None:
        return resolved
    subprocess.run([tmux_bin, "send-keys", "-t", target, resolved], check=True)
    return resolved


def score_pane_for_agent(pane: TmuxPane, agent: Mapping[str, Any]) -> int:
    metadata = agent.get("metadata") if isinstance(agent.get("metadata"), dict) else {}
    agent_cwd = str(metadata.get("cwd") or "")
    project = str(agent.get("project") or "")
    agent_id = str(agent.get("agent_id") or agent.get("id") or "")
    name = str(agent.get("name") or "")
    pane_text = f"{pane.title} {pane.cwd} {pane.current_command}".lower()
    score = 0

    if agent_cwd:
        if pane.cwd == agent_cwd:
            score += 80
        else:
            cwd_name = Path(agent_cwd).name.lower()
            if cwd_name and cwd_name in pane.cwd.lower():
                score += 20

    command = pane.current_command.lower()
    if command in {"codex", "node"} or "codex" in command:
        score += 30

    values = (
        (project, 20),
        (Path(agent_cwd).name if agent_cwd else "", 15),
        (agent_id, 10),
        (name, 10),
    )
    for value, points in values:
        token = value.strip().lower()
        if token and token in pane_text:
            score += points

    return score


def choose_pane_for_agent(
    panes: Sequence[TmuxPane],
    agent: Mapping[str, Any],
    *,
    min_score: int = 50,
) -> TmuxPane | None:
    scored = sorted(
        ((score_pane_for_agent(pane, agent), pane) for pane in panes),
        key=lambda item: (-item[0], item[1].target_label, item[1].pane_id),
    )
    if not scored or scored[0][0] < min_score:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None
    return scored[0][1]


def ranked_panes_for_agent(
    panes: Sequence[TmuxPane],
    agent: Mapping[str, Any],
) -> list[tuple[int, TmuxPane]]:
    return sorted(
        ((score_pane_for_agent(pane, agent), pane) for pane in panes),
        key=lambda item: (-item[0], item[1].target_label, item[1].pane_id),
    )


class TmuxControlService:
    def __init__(self, *, tmux_bin: str = "tmux") -> None:
        self.tmux_bin = tmux_bin
        self.controls: dict[str, PaneControlState] = {}
        self.liveness: dict[str, CaptureLiveness] = {}

    def state_for(self, agent_id: str) -> PaneControlState:
        return self.controls.setdefault(agent_id, PaneControlState())

    def delivery_metadata(self, agent_id: str) -> dict[str, Any]:
        state = self.controls.get(agent_id)
        if state is None:
            return {}
        data: dict[str, Any] = {}
        if state.selected_pane_id:
            data["tmux_pane_id"] = state.selected_pane_id
        if state.direct_enabled is not None:
            data["tmux_direct_enabled"] = state.direct_enabled
        return data

    def set_manual_pane(self, agent_id: str, pane_id: str) -> None:
        pane_id = pane_id.strip()
        if not TMUX_PANE_RE.match(pane_id):
            raise ValueError("invalid tmux pane id")
        state = self.state_for(agent_id)
        state.selected_pane_id = pane_id
        state.direct_enabled = True

    def use_auto_match(self, agent_id: str) -> None:
        state = self.state_for(agent_id)
        state.selected_pane_id = None
        state.direct_enabled = True

    def detach(self, agent_id: str) -> None:
        state = self.state_for(agent_id)
        state.selected_pane_id = None
        state.direct_enabled = False

    def set_direct_enabled(self, agent_id: str, enabled: bool) -> None:
        self.state_for(agent_id).direct_enabled = enabled

    def _pane_for_id(self, panes: Sequence[TmuxPane], pane_id: str) -> TmuxPane | None:
        for pane in panes:
            if pane.pane_id == pane_id or pane.target_label == pane_id:
                return pane
        return None

    def pane_status(
        self,
        agent: Mapping[str, Any] | None,
        forks: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not agent:
            return {
                "available": False,
                "status": "unavailable",
                "reason": "no agent selected",
                "panes": [],
            }
        agent_id = str(agent.get("agent_id") or agent.get("id") or "")
        state = self.state_for(agent_id)
        direct_enabled = state.direct_enabled is not False
        try:
            panes = list_panes(self.tmux_bin)
            error = None
        except Exception as exc:  # noqa: BLE001 - status must surface tmux errors.
            panes = []
            error = str(exc)

        ranked = ranked_panes_for_agent(panes, agent)
        pane_rows = [
            pane.browser_dict(score=score)
            for score, pane in ranked
        ]
        metadata = (
            agent.get("metadata") if isinstance(agent.get("metadata"), dict) else {}
        )
        pane_id = state.selected_pane_id or str(metadata.get("tmux_pane_id") or "")
        selected = self._pane_for_id(panes, pane_id) if pane_id else None
        reason = "manual pane selection" if state.selected_pane_id else ""
        if not selected and pane_id:
            reason = f"configured pane {pane_id} is unavailable"
        if not selected and not pane_id and not error:
            selected = choose_pane_for_agent(panes, agent)
            if selected:
                reason = "auto-matched by cwd/project scoring"
            elif ranked:
                top_score = ranked[0][0]
                tied = [pane for score, pane in ranked if score == top_score]
                if len(tied) > 1 and top_score >= 50:
                    reason = f"ambiguous tmux pane match at score {top_score}"
                else:
                    reason = "no unique pane met the match threshold"
            else:
                reason = "no tmux panes were returned"
        if error:
            reason = f"tmux unavailable: {error}"
        if not direct_enabled:
            reason = "direct tmux disabled for this agent"

        available = bool(selected and direct_enabled and not error)
        selected_data = selected.browser_dict() if selected else None
        capture = self.capture(agent_id, selected.pane_id) if available else None
        return {
            "agent_id": agent_id,
            "available": available,
            "status": "available" if available else "unavailable",
            "reason": reason,
            "direct_enabled": direct_enabled,
            "manual_pane_id": state.selected_pane_id,
            "selected_pane": selected_data,
            "panes": pane_rows,
            "capture": capture,
            "forks_seen": len(forks or []),
        }

    def capture(self, agent_id: str, pane_id: str, *, lines: int | None = None) -> dict[str, Any]:
        safe_lines = lines
        if safe_lines is None:
            safe_lines = int(os.getenv("PBX_TMUX_CAPTURE_LINES", "200"))
        safe_lines = max(0, min(int(safe_lines), 5000))
        now = time.time()
        try:
            text = capture_pane(pane_id, lines=safe_lines, tmux_bin=self.tmux_bin)
        except Exception as exc:  # noqa: BLE001 - capture status belongs in UI.
            return {
                "status": "unavailable",
                "level": "unavailable",
                "pane_id": pane_id,
                "text": "",
                "reason": str(exc),
                "captured_at": now,
                "lines": safe_lines,
            }
        key = f"{agent_id}:{pane_id}"
        state = self.liveness.get(key)
        if state is None or state.text != text:
            state = CaptureLiveness(
                text=text,
                last_changed_at=now,
                last_seen_at=now,
                pane_id=pane_id,
            )
            self.liveness[key] = state
            level = "active"
        else:
            state.last_seen_at = now
            age = now - state.last_changed_at
            stale_after = float(os.getenv("PBX_TMUX_STALE_SECONDS", "300"))
            idle_after = float(os.getenv("PBX_TMUX_IDLE_SECONDS", "60"))
            if age >= stale_after:
                level = "stale"
            elif age >= idle_after:
                level = "idle"
            else:
                level = "active"
        return {
            "status": level,
            "level": level,
            "pane_id": pane_id,
            "text": text,
            "reason": "",
            "captured_at": now,
            "changed_at": state.last_changed_at,
            "lines": safe_lines,
        }

    def send_direct_key(self, pane_id: str, key: str) -> str:
        return send_key(pane_id, key, tmux_bin=self.tmux_bin)
