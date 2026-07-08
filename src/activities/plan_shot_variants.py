"""Activity 4: plan_shot_variants.

Per PROJECT_SPEC.md §5.4 — the one LLM-dependent step. Calls an LLM once per
brief to produce 3 structurally distinct storyboards (different hook
angles). Uses Gemini's `response_schema` (structured output) rather than
prompt-only JSON instructions, so downstream parsing can't fail on stray
prose or markdown fences.

Uses Google's Gemini API rather than Anthropic's Claude API — a deliberate
swap from the original spec (see README): Gemini's API offers a genuine,
ongoing free tier (not a trial credit), which fits this project's
zero-paid-services constraint more directly than Anthropic's paid-by-default
API. `gemini-2.5-flash` was chosen empirically: `gemini-2.0-flash` returned a
hard zero-quota error on this key's free tier, and the `gemini-flash-latest`
alias was intermittently overloaded (503/504) during testing — `2.5-flash`
was the one that responded reliably.

Requires GEMINI_API_KEY in the environment — this activity cannot run
without it (see README for setup). Everything upstream (Activities 1-3) is
independently runnable without an API key.
"""

import json
import os
import sys

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from temporalio import activity
from temporalio.exceptions import ApplicationError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from activity_log import logged_activity  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
STORYBOARDS_PATH = os.path.join(DATA_DIR, "storyboards.json")

MODEL = "gemini-2.5-flash"

SHOT_TYPES = ["hook", "problem", "solution", "proof", "cta"]

# Non-retryable HTTP status codes from the Gemini API: the request itself is
# broken (bad schema, bad auth, wrong model name) and retrying with the same
# input will never succeed. 429 (rate limit) and 5xx (transient server
# issues, e.g. the 503/504s seen during development) are left retryable —
# Temporal's own RetryPolicy backs those off.
NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404}

STORYBOARD_SCHEMA = {
    "type": "object",
    "properties": {
        "storyboards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "hook_angle": {
                        "type": "string",
                        "description": "One-line description of this variant's hook strategy, e.g. 'fear-based cold open'",
                    },
                    "shots": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "duration_seconds": {"type": "number"},
                                "visual_description": {"type": "string"},
                                "on_screen_text": {"type": "string"},
                                "voiceover_line": {"type": "string"},
                                "shot_type": {"type": "string", "enum": SHOT_TYPES},
                            },
                            "required": [
                                "duration_seconds",
                                "visual_description",
                                "on_screen_text",
                                "voiceover_line",
                                "shot_type",
                            ],
                        },
                    },
                },
                "required": ["hook_angle", "shots"],
            },
        }
    },
    "required": ["storyboards"],
}

# Hardcoded per spec §5.4 ("hardcode 1-2 sample briefs for the demo").
SAMPLE_BRIEFS = [
    {
        "id": "budgeting_app_genz",
        "description": "15s ad for a budgeting app targeting Gen-Z",
        "target_audience": "Gen-Z (18-24), first jobs, lives paycheck to paycheck",
        "tone": "relatable financial anxiety -> relief",
        "duration_seconds": 15,
    },
]


def _brief_prompt(brief: dict) -> str:
    return (
        f"Ad brief:\n"
        f"- Description: {brief['description']}\n"
        f"- Target audience: {brief['target_audience']}\n"
        f"- Tone: {brief['tone']}\n"
        f"- Target duration: {brief['duration_seconds']} seconds\n\n"
        "Produce exactly 3 structurally distinct storyboards for this brief, each with a "
        "different hook angle (e.g. fear-based cold open, curiosity-based question, "
        "social-proof/testimonial cold open). Each storyboard is an ordered list of shots "
        "covering the full target duration, with shot_type progressing sensibly "
        "(hook -> problem -> solution -> proof -> cta) though not every storyboard needs all five."
    )


def plan_shot_variants_impl(brief: dict) -> dict:
    if os.path.exists(STORYBOARDS_PATH):
        with open(STORYBOARDS_PATH) as f:
            cached = json.load(f)
        if cached.get(brief["id"]):
            print(f"[plan_shot_variants] cache hit: {brief['id']}")
            return cached[brief["id"]]

    if not os.environ.get("GEMINI_API_KEY"):
        raise ApplicationError(
            "GEMINI_API_KEY is not set — this activity cannot run without it. "
            "See README for setup.",
            non_retryable=True,
        )

    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        # Temporal owns retry backoff, not the SDK — one attempt per call.
        http_options=types.HttpOptions(
            timeout=60_000, retry_options=types.HttpRetryOptions(attempts=1)
        ),
    )
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=_brief_prompt(brief),
            config=types.GenerateContentConfig(
                system_instruction=(
                    "You are a senior ad creative director. Generate structurally distinct "
                    "storyboards as data, not prose. Do not repeat the same hook angle twice."
                ),
                response_mime_type="application/json",
                response_schema=STORYBOARD_SCHEMA,
            ),
        )
    except genai_errors.APIError as e:
        if e.code in NON_RETRYABLE_STATUS_CODES:
            raise ApplicationError(f"non-retryable Gemini API error: {e}", non_retryable=True) from e
        raise

    finish_reason = response.candidates[0].finish_reason
    if finish_reason not in (types.FinishReason.STOP, None):
        raise ApplicationError(
            f"Gemini did not finish normally (finish_reason={finish_reason}) — "
            "declined, filtered, or truncated the storyboard request",
            non_retryable=True,
        )

    result = json.loads(response.text)

    os.makedirs(DATA_DIR, exist_ok=True)
    all_storyboards = {}
    if os.path.exists(STORYBOARDS_PATH):
        with open(STORYBOARDS_PATH) as f:
            all_storyboards = json.load(f)
    all_storyboards[brief["id"]] = result
    with open(STORYBOARDS_PATH, "w") as f:
        json.dump(all_storyboards, f, indent=2)

    return result


@activity.defn
@logged_activity("plan_shot_variants")
def plan_shot_variants(brief: dict) -> dict:
    return plan_shot_variants_impl(brief)


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(os.path.join(DATA_DIR, "..", ".env"))

    for b in SAMPLE_BRIEFS:
        out = plan_shot_variants_impl(b)
        print(f"\n{b['id']}: {len(out['storyboards'])} storyboards generated")
        for sb in out["storyboards"]:
            print(f"  - {sb['hook_angle']} ({len(sb['shots'])} shots)")
