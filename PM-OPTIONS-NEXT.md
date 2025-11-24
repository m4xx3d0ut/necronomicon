# PM Automation Options (Next Steps)

## Option 1: SSE sidecar listener
- **What:** Run `tools/pm_task_stream_listener.py` subscribed to
  `/api/task_registry/stream`. It outputs `task_registry` events as JSON. Hook
  its stdout to a small script to trigger follow-on actions (Slack notify, CI,
  `pm_copy_from_dev`+`pm_confirm_task`, etc.) without involving the PM LLM.
- **Pros:** Near‑real‑time push; zero extra tokens; trivial to run alongside the
  backend; no PM LLM needed for routine notifications.
- **Cons:** Requires a long‑lived process and your own glue for reactions; you
  must add reconnect/backoff if desired; logic for auto-accept still needs to be
  scripted.
- **Quick start:** `python tools/pm_task_stream_listener.py --url http://localhost:8800/api/task_registry/stream`

## Option 2: Skip PM LLM on routine reviews
- **What:** When auto-review succeeds (copy evidence + accept), suppress PM LLM
  generation entirely, emitting only a short log. Invoke PM LLM only on
  failures/changes_requested/blocked.
- **Pros:** Max token savings; fastest completions; less log noise.
- **Cons:** Requires PM harness changes (outside this repo) to short-circuit
  LLM calls; less human-readable commentary unless you add lightweight logs;
  nuanced feedback still needs the LLM path.

## Recommended path
Start with Option 1 (sidecar listener + small reaction script) to get push
behavior now with minimal risk. Later, implement Option 2 in the PM harness to
eliminate PM LLM use on successful auto-review paths.
