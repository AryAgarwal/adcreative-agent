"""Activity 7: rank_and_present.

Per PROJECT_SPEC.md §5.7. Sorts scored variants, writes the winner plus both
runners-up (each with its own full score breakdown, so rejection reasoning
is visible, not hidden) to data/final_result.json.
"""

import json
import os
import sys

from temporalio import activity

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from activity_log import logged_activity  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
RUBRIC_WEIGHTS_PATH = os.path.join(DATA_DIR, "rubric_weights.json")
FINAL_RESULT_PATH = os.path.join(DATA_DIR, "final_result.json")


def rank_and_present_impl(brief_id: str, scored_storyboards: list) -> dict:
    ranked = sorted(scored_storyboards, key=lambda s: -s["total_score"])

    with open(RUBRIC_WEIGHTS_PATH) as f:
        rubric = json.load(f)

    result = {
        "brief_id": brief_id,
        "winner": ranked[0],
        "runners_up": ranked[1:],
        "rubric_sample_size": rubric["sample_size"],
        "proxy_type": rubric["proxy_type"],
        "rubric_caveat": rubric["caveat"],
    }

    with open(FINAL_RESULT_PATH, "w") as f:
        json.dump(result, f, indent=2)

    return result


@activity.defn
@logged_activity("rank_and_present")
def rank_and_present(brief_id: str, scored_storyboards: list) -> dict:
    return rank_and_present_impl(brief_id, scored_storyboards)


if __name__ == "__main__":
    import sys

    from score_variants import score_variants_impl

    brief_id = sys.argv[1] if len(sys.argv) > 1 else "budgeting_app_genz"
    scored = score_variants_impl(brief_id)
    result = rank_and_present_impl(brief_id, scored)
    print(f"Winner: {result['winner']['storyboard']['hook_angle']} (score={result['winner']['total_score']})")
    for r in result["runners_up"]:
        print(f"Runner-up: {r['storyboard']['hook_angle']} (score={r['total_score']})")
