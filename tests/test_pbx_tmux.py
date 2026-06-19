import subprocess
import json

import pytest

from server import pbx_tmux
from server.pbx_tmux import TmuxControlService, TmuxPane


def pane(
    pane_id,
    *,
    cwd="/repo/necronomicon",
    title="necronomicon",
    command="codex",
):
    return TmuxPane(
        session_name="agent-pbx",
        window_index="0",
        pane_index=pane_id.strip("%"),
        pane_id=pane_id,
        active=True,
        current_command=command,
        title=title,
        cwd=cwd,
        width=120,
        height=40,
        history_size=500,
        window_name="work",
    )


def test_send_text_uses_bracketed_buffer_paste_and_separate_submit(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(pbx_tmux.subprocess, "run", fake_run)
    monkeypatch.setattr(pbx_tmux.time, "sleep", lambda _seconds: None)

    pbx_tmux.send_text("%12", "/status\nnext", tmux_bin="tmux")

    assert calls[0][0] == ["tmux", "load-buffer", "-b", calls[0][0][3], "-"]
    assert calls[0][1]["input"] == "/status\nnext"
    assert calls[1][0][:3] == ["tmux", "paste-buffer", "-p"]
    assert "-d" in calls[1][0]
    assert calls[2][0] == ["tmux", "send-keys", "-t", "%12", "C-m"]


def test_bracketed_paste_escape_hatch(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setenv("AGENT_PBX_TUI_TMUX_BRACKETED_PASTE", "0")
    monkeypatch.setattr(pbx_tmux.subprocess, "run", fake_run)
    monkeypatch.setattr(pbx_tmux.time, "sleep", lambda _seconds: None)

    pbx_tmux.send_text("%12", "hello", tmux_bin="tmux")

    assert calls[1][:2] == ["tmux", "paste-buffer"]
    assert "-p" not in calls[1]


def test_pane_status_prefers_metadata_pane(monkeypatch):
    service = TmuxControlService()
    monkeypatch.setattr(pbx_tmux, "list_panes", lambda _tmux_bin: [pane("%12")])
    monkeypatch.setattr(pbx_tmux, "capture_pane", lambda *_args, **_kwargs: "ready")
    agent = {
        "agent_id": "codex-necronomicon",
        "project": "necronomicon",
        "metadata": {"tmux_pane_id": "%12", "cwd": "/repo/necronomicon"},
    }

    status = service.pane_status(agent)

    assert status["available"] is True
    assert status["selected_pane"]["pane_id"] == "%12"
    assert status["capture"]["text"] == "ready"


def test_pane_status_reports_ambiguous_auto_match(monkeypatch):
    service = TmuxControlService()
    panes = [pane("%12"), pane("%13")]
    monkeypatch.setattr(pbx_tmux, "list_panes", lambda _tmux_bin: panes)
    agent = {
        "agent_id": "codex-necronomicon",
        "project": "necronomicon",
        "metadata": {"cwd": "/repo/necronomicon"},
    }

    status = service.pane_status(agent)

    assert status["available"] is False
    assert "ambiguous" in status["reason"]


def test_detach_disables_direct_metadata():
    service = TmuxControlService()

    service.set_manual_pane("agent-1", "%2")
    service.detach("agent-1")

    assert service.delivery_metadata("agent-1") == {"tmux_direct_enabled": False}


def test_safe_direct_key(monkeypatch):
    calls = []
    monkeypatch.setattr(
        pbx_tmux.subprocess,
        "run",
        lambda args, **kwargs: calls.append(args)
        or subprocess.CompletedProcess(args, 0),
    )

    key = pbx_tmux.send_key("%12", "Ctrl-C")

    assert key == "C-c"
    assert calls == [["tmux", "send-keys", "-t", "%12", "C-c"]]


def test_unsafe_direct_key_is_rejected():
    with pytest.raises(ValueError):
        pbx_tmux.send_key("%12", "C-z")


def test_fixture_tmux_data_is_deterministic(monkeypatch):
    monkeypatch.setenv(
        "PBX_TMUX_FIXTURE_JSON",
        json.dumps(
            {
                "panes": [{"pane_id": "%42", "cwd": "/repo", "title": "demo"}],
                "captures": {"%42": "fixture capture"},
            }
        ),
    )

    panes = pbx_tmux.list_panes()
    text = pbx_tmux.capture_pane("%42")
    key = pbx_tmux.send_key("%42", "Escape")

    assert panes[0].pane_id == "%42"
    assert text == "fixture capture"
    assert key == "Escape"
