"""Activity 5: generate_visuals.

Per PROJECT_SPEC.md §5.5. For each shot's visual_description, GET a free
Pollinations.ai image and save it locally. Skips any image already on disk
so a retried/resumed activity doesn't re-download completed work.
"""

import json
import os
import sys
import time
from urllib.parse import quote

import requests
from temporalio import activity

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from activity_log import logged_activity  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
IMAGES_DIR = os.path.join(DATA_DIR, "images")
STORYBOARDS_PATH = os.path.join(DATA_DIR, "storyboards.json")

POLLINATIONS_URL = "https://image.pollinations.ai/prompt/{prompt}"
TIMEOUT_S = 60


def _maybe_heartbeat(detail: str):
    try:
        activity.heartbeat(detail)
    except RuntimeError:
        pass


def _download_image(prompt: str, dest_path: str) -> bool:
    if os.path.exists(dest_path):
        return True
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    url = POLLINATIONS_URL.format(prompt=quote(prompt))
    try:
        resp = requests.get(url, timeout=TIMEOUT_S)
        resp.raise_for_status()
        with open(dest_path, "wb") as f:
            f.write(resp.content)
        return True
    except requests.RequestException as e:
        print(f"[generate_visuals] failed to fetch image for prompt {prompt!r}: {e}")
        return False


def generate_visuals_impl(brief_id: str) -> dict:
    with open(STORYBOARDS_PATH) as f:
        all_data = json.load(f)
    storyboards = all_data[brief_id]["storyboards"]

    for sb_idx, storyboard in enumerate(storyboards):
        for shot_idx, shot in enumerate(storyboard["shots"]):
            relative_path = f"{brief_id}/variant{sb_idx}/shot{shot_idx}.jpg"
            dest = os.path.join(IMAGES_DIR, relative_path)
            ok = _download_image(shot["visual_description"], dest)
            shot["image_path"] = relative_path if ok else None
            _maybe_heartbeat(f"variant{sb_idx} shot{shot_idx}")
            if not ok:
                time.sleep(1)  # brief pause before Temporal's own retry policy kicks in

    # Persist image paths back into storyboards.json under the same brief_id key
    all_data[brief_id]["storyboards"] = storyboards
    with open(STORYBOARDS_PATH, "w") as f:
        json.dump(all_data, f, indent=2)

    return {"brief_id": brief_id, "storyboards": storyboards}


@activity.defn
@logged_activity("generate_visuals")
def generate_visuals(brief_id: str) -> dict:
    return generate_visuals_impl(brief_id)


if __name__ == "__main__":
    import sys

    brief_id = sys.argv[1] if len(sys.argv) > 1 else "budgeting_app_genz"
    out = generate_visuals_impl(brief_id)
    total_shots = sum(len(sb["shots"]) for sb in out["storyboards"])
    ok_shots = sum(1 for sb in out["storyboards"] for s in sb["shots"] if s["image_path"])
    print(f"\n{ok_shots}/{total_shots} images ready under {IMAGES_DIR}/{brief_id}/")
