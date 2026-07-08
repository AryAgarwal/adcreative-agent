"""AdCreativeWorkflow — the Temporal orchestration for the full pipeline.

Per PROJECT_SPEC.md §4. This module is pure orchestration: sequencing,
retry policies, and timeouts. No file I/O, no network calls, and no heavy
imports at module scope — those live in the activities modules, which are
imported here via `workflow.unsafe.imports_passed_through()` so Temporal's
deterministic-replay sandbox doesn't try to sandbox cv2/torch/genai/etc.
(those modules never execute inside workflow replay; only the function
*references* are needed here, to schedule them on the activity worker).
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from activities.derive_rubric_weights import derive_rubric_weights
    from activities.extract_creative_features import extract_creative_features
    from activities.generate_visuals import generate_visuals
    from activities.plan_shot_variants import plan_shot_variants
    from activities.rank_and_present import rank_and_present
    from activities.scrape_reference_ads import scrape_reference_ads
    from activities.score_variants import score_variants


def _retry(initial_s: float, max_interval_s: float, max_attempts: int) -> RetryPolicy:
    return RetryPolicy(
        initial_interval=timedelta(seconds=initial_s),
        backoff_coefficient=2.0,
        maximum_interval=timedelta(seconds=max_interval_s),
        maximum_attempts=max_attempts,
    )


@workflow.defn
class AdCreativeWorkflow:
    @workflow.run
    async def run(self, params: dict) -> dict:
        category = params["category"]
        brief = params["brief"]

        ads = await workflow.execute_activity(
            scrape_reference_ads,
            category,
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=_retry(1, 30, 3),
        )

        features = await workflow.execute_activity(
            extract_creative_features,
            ads,
            start_to_close_timeout=timedelta(minutes=40),
            heartbeat_timeout=timedelta(seconds=90),
            retry_policy=_retry(5, 60, 3),
        )

        rubric = await workflow.execute_activity(
            derive_rubric_weights,
            args=[features, ads],
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=_retry(1, 20, 2),
        )

        storyboards_result = await workflow.execute_activity(
            plan_shot_variants,
            brief,
            start_to_close_timeout=timedelta(seconds=120),
            retry_policy=_retry(10, 120, 3),
        )

        await workflow.execute_activity(
            generate_visuals,
            brief["id"],
            start_to_close_timeout=timedelta(minutes=10),
            heartbeat_timeout=timedelta(seconds=60),
            retry_policy=_retry(2, 30, 5),
        )

        scored = await workflow.execute_activity(
            score_variants,
            brief["id"],
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=_retry(1, 15, 2),
        )

        final_result = await workflow.execute_activity(
            rank_and_present,
            args=[brief["id"], scored],
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=_retry(1, 15, 3),
        )

        return {
            "ads_sampled": len(ads),
            "rubric_sample_size": rubric["sample_size"],
            "storyboard_count": len(storyboards_result["storyboards"]),
            "final_result": final_result,
        }
