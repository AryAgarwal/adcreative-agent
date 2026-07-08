# Demo Script: crash/resume

This is the core "wow moment" of the project — a worker process dying mid-run doesn't lose progress or re-pay for finished work, because Temporal persists workflow state server-side, not in the worker's memory.

## Setup (once)

```bash
temporal server start-dev
```

In a second terminal:

```bash
export GEMINI_API_KEY=...   # only needed if you want the run to get past Activity 4
cd src
```

## Option A — kill between activities (the literal spec scenario)

1. Start the worker: `../venv/bin/python worker.py`
2. In a third terminal: `../venv/bin/python run_workflow.py --fresh`
3. Watch the worker's stdout (or the frontend's log panel at `localhost:8000` if you've started `uvicorn server.app:app --port 8000`). Wait until an activity prints its completion — e.g. `derive_rubric_weights` finishes.
4. **Kill the worker**: `kill -9 <worker_pid>` (find it with `ps aux | grep worker.py`), or just Ctrl+C the worker terminal for a graceful stop.
5. Restart it: `../venv/bin/python worker.py`
6. Observe: the workflow resumes at the next activity (`plan_shot_variants`). The completed activities are **not** re-invoked — Temporal replays their results from the server-persisted event history. You can confirm this by checking `data/workflow_log.jsonl`: no new `"running"` entry appears for any activity that had already completed before the kill.

## Option B — kill mid-activity (proves per-ad checkpointing too)

`extract_creative_features` (Activity 2) is the one long-running activity — good for showing a genuine mid-flight crash, not just a between-steps one.

1. Delete `data/features.json` (keep `data/reference_ads.json` and `data/raw_ads/*.mp4`) to force a real recompute instead of an instant cache hit:
   ```bash
   rm data/features.json
   ```
2. Start the worker and kick off a fresh run as in steps 1-2 above.
3. Watch `data/features.json` grow (`python3 -c "import json; print(len(json.load(open('data/features.json'))))"`) — each line represents one fully-processed ad, written incrementally so a crash loses at most one ad's work.
4. Once 2-3 ads are done, `kill -9` the worker mid-processing of the next one.
5. Restart the worker.
6. Observe two things at once:
   - `scrape_reference_ads` (Activity 1, already complete before the kill) is **not** re-invoked — Temporal's replay skips it entirely.
   - `extract_creative_features` **is** re-invoked (Temporal doesn't know how far into an incomplete activity you got — only "did it finish or not"), but it immediately skips every ad already present in `features.json` and only processes the remainder. This is the local idempotency layer doing its job on top of Temporal's own replay guarantee.

This exact sequence was run during development: the worker was killed while EasyOCR was still loading on ad #1 of 9 (no ad had been checkpointed yet), restarted, and resumed correctly — `scrape_reference_ads` was never re-invoked, and `extract_creative_features` restarted cleanly from ad #1 (since nothing had been checkpointed before the kill) and proceeded through the rest without issue.

## What you're actually seeing

- **Temporal's guarantee**: a workflow's event history lives on the Temporal server, not in the worker process. A dead worker just means no one is currently executing the next step — the workflow itself is untouched and waiting. Any worker (the same one restarted, or a different one entirely) that polls the same task queue can pick up exactly where things left off.
- **The idempotency layer on top**: per-activity local caching (`reference_ads.json`, per-ad entries in `features.json`, per-image files under `data/images/`) means that even if an *activity* has to restart from its own beginning (because it never finished), it doesn't redo already-completed sub-units of work — most importantly, it never re-calls the Gemini API (Activity 4) or re-downloads an image that's already on disk (Activity 5) once those sub-units are marked done.
