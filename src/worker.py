"""Temporal worker entrypoint. Run with: python src/worker.py

Registers AdCreativeWorkflow and all 7 activities, then polls the task
queue. To see the crash/resume demo: kill this process (Ctrl+C or `kill`)
after an activity completes, then start it again — the workflow resumes at
the next activity without re-running completed ones. See
docs/DEMO_SCRIPT.md.

Activities are plain `def`, not `async def` — they call blocking libraries
(opencv, easyocr, torch, the Gemini SDK, requests, subprocess) directly.
Running blocking code inside an `async def` activity would block Temporal's
event loop, silently preventing activity.heartbeat() from ever reaching the
server — the heartbeat call returns immediately in-process, but the network
send waits on the same blocked loop. That surfaced during development as
extract_creative_features (many minutes of real OpenCV/EasyOCR/whisper work
across 9 ads) hitting a heartbeat timeout and failing the whole workflow
even though heartbeats were being called throughout. Fix: sync activities
run in a real OS thread pool via `activity_executor`, so the event loop
stays free to flush heartbeats while an activity does CPU/IO-bound work.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

load_dotenv()  # picks up GEMINI_API_KEY from .env at the repo root, if present

from temporalio.client import Client
from temporalio.worker import Worker

from activities.derive_rubric_weights import derive_rubric_weights
from activities.extract_creative_features import extract_creative_features
from activities.generate_visuals import generate_visuals
from activities.plan_shot_variants import plan_shot_variants
from activities.rank_and_present import rank_and_present
from activities.scrape_reference_ads import scrape_reference_ads
from activities.score_variants import score_variants
from workflow import AdCreativeWorkflow

TASK_QUEUE = "adcreative-task-queue"


async def main():
    client = await Client.connect("localhost:7233")
    with ThreadPoolExecutor(max_workers=8) as activity_executor:
        worker = Worker(
            client,
            task_queue=TASK_QUEUE,
            workflows=[AdCreativeWorkflow],
            activities=[
                scrape_reference_ads,
                extract_creative_features,
                derive_rubric_weights,
                plan_shot_variants,
                generate_visuals,
                score_variants,
                rank_and_present,
            ],
            activity_executor=activity_executor,
        )
        print(f"Worker started, polling task queue '{TASK_QUEUE}'. Ctrl+C to stop.")
        await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
