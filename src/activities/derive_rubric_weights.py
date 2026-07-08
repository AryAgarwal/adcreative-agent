"""Activity 3: derive_rubric_weights.

Per PROJECT_SPEC.md §5.3 — the step that must feel data-grounded, not
decorative. With only a handful of samples, this is deliberately a simple
Pearson-correlation-vs-proxy approach, explicitly framed as "rough but
real": raw correlations and sample size are always reported alongside the
weight, and any feature without enough non-null observations is flagged
`insufficient_signal` and given a flat prior weight instead of a
fake-confident computed one.
"""

import json
import os
import sys

import numpy as np
from scipy import stats
from temporalio import activity

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from activity_log import logged_activity  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
REFERENCE_ADS_PATH = os.path.join(DATA_DIR, "reference_ads.json")
FEATURES_PATH = os.path.join(DATA_DIR, "features.json")
RUBRIC_WEIGHTS_PATH = os.path.join(DATA_DIR, "rubric_weights.json")

# Minimum non-null (feature, proxy) pairs required before we trust a
# correlation at all. Below this, an "insufficient signal" flag beats a
# confident-sounding number computed from 2-3 data points.
MIN_SAMPLE_SIZE = 5

NUMERIC_FEATURES = [
    "first_cut_time_s",
    "cuts_per_second",
    "text_in_first_2s",
    "text_density",
    "audio_energy_variance",
]


def _to_numeric(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    return float(value)


def derive_rubric_weights_impl(features: list = None, ads: list = None) -> dict:
    os.makedirs(DATA_DIR, exist_ok=True)

    if features is None:
        with open(FEATURES_PATH) as f:
            features = json.load(f)
    if ads is None:
        with open(REFERENCE_ADS_PATH) as f:
            ads = json.load(f)

    proxy_by_id = {a["id"]: a["performance_proxy"] for a in ads}
    proxy_type = ads[0]["proxy_type"] if ads else "unknown"

    correlations = []
    for feature_name in NUMERIC_FEATURES:
        pairs = []
        for row in features:
            proxy = proxy_by_id.get(row["ad_id"])
            value = _to_numeric(row.get(feature_name))
            if proxy is not None and value is not None:
                pairs.append((value, float(proxy)))

        n = len(pairs)
        if n < MIN_SAMPLE_SIZE or len(set(v for v, _ in pairs)) < 2:
            correlations.append(
                {
                    "feature": feature_name,
                    "r": None,
                    "p_value": None,
                    "sample_size": n,
                    "insufficient_signal": True,
                    "note": (
                        f"insufficient signal for {feature_name} (n={n}, need >={MIN_SAMPLE_SIZE} "
                        "non-null, non-constant observations) — defaulting to a flat prior weight "
                        "rather than a confident-sounding computed one"
                    ),
                }
            )
            continue

        values = np.array([v for v, _ in pairs])
        proxies = np.array([p for _, p in pairs])
        r, p_value = stats.pearsonr(values, proxies)
        correlations.append(
            {
                "feature": feature_name,
                "r": float(r),
                "p_value": float(p_value),
                "sample_size": n,
                "insufficient_signal": False,
                "note": f"Pearson r={r:.3f} (p={p_value:.3f}) across n={n} reference ads",
            }
        )

    # Weight = |r| for features with signal, a flat prior for those without;
    # both pools are then renormalized together so all weights sum to 1.
    flat_prior = 1.0 / len(NUMERIC_FEATURES)
    raw_weights = [
        abs(c["r"]) if not c["insufficient_signal"] else flat_prior for c in correlations
    ]
    total = sum(raw_weights) or 1.0
    for c, raw in zip(correlations, raw_weights):
        c["weight"] = round(raw / total, 4)

    sample_size = len(features)
    result = {
        "correlations": correlations,
        "sample_size": sample_size,
        "proxy_type": proxy_type,
        "min_sample_size_threshold": MIN_SAMPLE_SIZE,
        "caveat": (
            f"Derived from only {sample_size} reference ads using an imperfect performance proxy "
            f"({proxy_type}). Correlations at this sample size are directional, not statistically "
            "reliable — treat weights as a rough, real-data-grounded starting point, not a validated model."
        ),
    }

    with open(RUBRIC_WEIGHTS_PATH, "w") as f:
        json.dump(result, f, indent=2)

    return result


@activity.defn
@logged_activity("derive_rubric_weights")
def derive_rubric_weights(features: list = None, ads: list = None) -> dict:
    return derive_rubric_weights_impl(features, ads)


if __name__ == "__main__":
    rubric = derive_rubric_weights_impl()
    print(json.dumps(rubric, indent=2))
