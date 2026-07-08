"""Activity 6: score_variants.

Per PROJECT_SPEC.md §5.6 — no LLM call here. Scores each storyboard variant's
own structured shot data (duration, shot_type, on_screen_text) against the
DATA-DERIVED rubric from Activity 3, not a fresh LLM opinion.

Scoring rule (kept deliberately simple and literally traceable, matching the
spec's own worked example: "text-in-hook: present, r=0.38 -> +0.38"):
  contribution = r * normalized_value
where `r` is the signed real-ad correlation for that feature (so direction
matters — a feature that correlated *negatively* with the proxy penalizes a
storyboard that has more of it) and `normalized_value` is the storyboard's
own feature value scaled to [0, 1] using the reference sample's observed
range (booleans are already 0/1).

Not every rubric feature can be inferred from a text storyboard —
`audio_energy_variance` requires actual audio and is excluded here, with the
excluded weight surfaced rather than silently dropped. Features whose
upstream correlation was flagged `insufficient_signal` also contribute 0,
with the reason carried into the rationale, rather than scoring against a
number we already said wasn't trustworthy.
"""

import json
import os
import sys

from temporalio import activity

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from activity_log import logged_activity  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
FEATURES_PATH = os.path.join(DATA_DIR, "features.json")
RUBRIC_WEIGHTS_PATH = os.path.join(DATA_DIR, "rubric_weights.json")

# Features inferable from a storyboard's own structured shot data.
# audio_energy_variance is intentionally absent: no audio exists yet at the
# storyboard stage.
INFERABLE_FEATURES = {"first_cut_time_s", "cuts_per_second", "text_in_first_2s", "text_density"}


def _storyboard_features(storyboard: dict) -> dict:
    shots = storyboard["shots"]
    total_duration = sum(s["duration_seconds"] for s in shots) or 1.0

    first_cut_time_s = shots[0]["duration_seconds"] if len(shots) > 1 else None
    cuts_per_second = (len(shots) - 1) / total_duration if len(shots) > 1 else 0.0

    t = 0.0
    text_in_first_2s = False
    text_shots = 0
    for s in shots:
        if t < 2.0 and s.get("on_screen_text"):
            text_in_first_2s = True
        if s.get("on_screen_text"):
            text_shots += 1
        t += s["duration_seconds"]
    text_density = text_shots / len(shots) if shots else 0.0

    return {
        "first_cut_time_s": first_cut_time_s,
        "cuts_per_second": cuts_per_second,
        "text_in_first_2s": text_in_first_2s,
        "text_density": text_density,
    }


def _reference_ranges(features: list) -> dict:
    """min/max per numeric feature across the reference-ad sample, for normalization."""
    ranges = {}
    for feature_name in ("first_cut_time_s", "cuts_per_second", "text_density"):
        values = [row[feature_name] for row in features if row.get(feature_name) is not None]
        if values:
            ranges[feature_name] = (min(values), max(values))
    return ranges


def _normalize(feature_name: str, value, ranges: dict) -> float:
    if feature_name == "text_in_first_2s":
        return 1.0 if value else 0.0
    if value is None:
        return 0.0
    lo, hi = ranges.get(feature_name, (0.0, 1.0))
    if hi == lo:
        return 0.5
    return max(0.0, min(1.0, (value - lo) / (hi - lo)))


def score_storyboard(storyboard: dict, rubric: dict, ranges: dict) -> dict:
    sb_features = _storyboard_features(storyboard)
    correlations_by_feature = {c["feature"]: c for c in rubric["correlations"]}

    breakdown = []
    total_score = 0.0
    for feature_name, corr in correlations_by_feature.items():
        if feature_name not in INFERABLE_FEATURES:
            breakdown.append(
                {
                    "feature": feature_name,
                    "value": None,
                    "weight": corr["weight"],
                    "contribution": 0.0,
                    "rationale": f"{feature_name} cannot be inferred from a storyboard (no audio/video yet) — excluded from scoring, contributes 0",
                }
            )
            continue

        raw_value = sb_features[feature_name]
        if corr["insufficient_signal"] or corr["r"] is None:
            breakdown.append(
                {
                    "feature": feature_name,
                    "value": raw_value,
                    "weight": corr["weight"],
                    "contribution": 0.0,
                    "rationale": f"{feature_name}: upstream correlation had insufficient signal ({corr['note']}) — not scored, contributes 0",
                }
            )
            continue

        normalized = _normalize(feature_name, raw_value, ranges)
        contribution = corr["r"] * normalized
        total_score += contribution
        breakdown.append(
            {
                "feature": feature_name,
                "value": raw_value,
                "weight": corr["weight"],
                "contribution": round(contribution, 4),
                "rationale": (
                    f"{feature_name}: value={raw_value!r} (normalized={normalized:.2f}). "
                    f"This feature had r={corr['r']:.3f} with the performance proxy across "
                    f"n={corr['sample_size']} reference ads -> contributes {contribution:+.3f} to score"
                ),
            }
        )

    return {"storyboard": storyboard, "total_score": round(total_score, 4), "breakdown": breakdown}


def score_variants_impl(brief_id: str) -> list:
    with open(DATA_DIR + "/storyboards.json") as f:
        storyboards = json.load(f)[brief_id]["storyboards"]
    with open(RUBRIC_WEIGHTS_PATH) as f:
        rubric = json.load(f)
    with open(FEATURES_PATH) as f:
        features = json.load(f)

    ranges = _reference_ranges(features)
    scored = [score_storyboard(sb, rubric, ranges) for sb in storyboards]
    return scored


@activity.defn
@logged_activity("score_variants")
def score_variants(brief_id: str) -> list:
    return score_variants_impl(brief_id)


if __name__ == "__main__":
    import sys

    brief_id = sys.argv[1] if len(sys.argv) > 1 else "budgeting_app_genz"
    scored = score_variants_impl(brief_id)
    for i, s in enumerate(sorted(scored, key=lambda x: -x["total_score"])):
        print(f"\nVariant {i} ({s['storyboard']['hook_angle']}): score={s['total_score']}")
        for b in s["breakdown"]:
            print(f"  {b['rationale']}")
