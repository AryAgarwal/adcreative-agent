"""Structured progress log that activities append to as they run.

Per PROJECT_SPEC.md §6, the frontend's workflow/orchestration panel reads
this file rather than parsing Temporal's history API directly — simpler,
and explicitly allowed by the spec ("or just tail a structured log file the
workflow writes to"). Writing happens inside activities (real I/O is fine
there); workflow.py itself never touches this file.
"""

import functools
import json
import os
import time

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
LOG_PATH = os.path.join(DATA_DIR, "workflow_log.jsonl")


def log_activity_status(activity_name: str, status: str, detail: str = "") -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(
            json.dumps(
                {
                    "activity": activity_name,
                    "status": status,
                    "detail": detail,
                    "timestamp": time.time(),
                }
            )
            + "\n"
        )


def reset_log() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    open(LOG_PATH, "w").close()


def logged_activity(name: str):
    """Wraps a *synchronous* activity entrypoint to log running/completed/failed
    to workflow_log.jsonl. Standalone *_impl() calls are unaffected.

    Activities here are plain `def`, not `async def` — they call blocking
    libraries (opencv, easyocr, torch, the Gemini SDK, requests,
    subprocess) directly, and running that on Temporal's async event loop
    would block it, preventing activity.heartbeat() from actually reaching
    the server and causing spurious heartbeat timeouts. Sync activities run
    in the Worker's activity_executor thread pool instead (see worker.py).
    """

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            log_activity_status(name, "running")
            try:
                result = fn(*args, **kwargs)
                log_activity_status(name, "completed")
                return result
            except Exception as e:
                log_activity_status(name, "failed", detail=str(e))
                raise

        return wrapper

    return decorator
