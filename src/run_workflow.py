"""Client script to kick off a workflow execution. Run with:
    python src/run_workflow.py

Uses a fixed workflow ID so the crash/resume demo can reconnect to the same
running execution after restarting the worker. Pass --fresh to reset the
progress log (data/workflow_log.jsonl) for a clean demo run — do NOT pass
this after killing the worker mid-run, since that would erase the log the
resume demo is meant to show.
"""

import asyncio
import sys

from temporalio.client import Client

from activities.plan_shot_variants import SAMPLE_BRIEFS
from activity_log import reset_log
from worker import TASK_QUEUE
from workflow import AdCreativeWorkflow

WORKFLOW_ID = "adcreative-demo-run"


async def main():
    if "--fresh" in sys.argv:
        reset_log()

    client = await Client.connect("localhost:7233")
    brief = SAMPLE_BRIEFS[0]

    result = await client.execute_workflow(
        AdCreativeWorkflow.run,
        {"category": "fintech_and_adjacent", "brief": brief},
        id=WORKFLOW_ID,
        task_queue=TASK_QUEUE,
    )

    print("\n=== Workflow complete ===")
    print(f"Ads sampled: {result['ads_sampled']}")
    print(f"Rubric sample size: {result['rubric_sample_size']}")
    print(f"Storyboard variants: {result['storyboard_count']}")
    winner = result["final_result"]["winner"]
    print(f"Winner: {winner['storyboard']['hook_angle']} (score={winner['total_score']})")


if __name__ == "__main__":
    asyncio.run(main())
