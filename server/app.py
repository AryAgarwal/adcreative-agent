"""FastAPI server: serves the static frontend + two read endpoints.

Per PROJECT_SPEC.md §6. Read-only — this process never touches Temporal or
kicks off workflows; it just tails the JSON files the pipeline writes.
Run with: uvicorn server.app:app --reload --port 8000
"""

import json
import os

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
LOG_PATH = os.path.join(DATA_DIR, "workflow_log.jsonl")
FINAL_RESULT_PATH = os.path.join(DATA_DIR, "final_result.json")

ACTIVITIES_IN_ORDER = [
    "scrape_reference_ads",
    "extract_creative_features",
    "derive_rubric_weights",
    "plan_shot_variants",
    "generate_visuals",
    "score_variants",
    "rank_and_present",
]

app = FastAPI()


@app.get("/api/log")
def get_log():
    entries = []
    if os.path.exists(LOG_PATH):
        with open(LOG_PATH) as f:
            for line in f:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))

    latest_status = {name: "pending" for name in ACTIVITIES_IN_ORDER}
    retry_counts = {name: 0 for name in ACTIVITIES_IN_ORDER}
    for entry in entries:
        name = entry["activity"]
        if name not in latest_status:
            continue
        if entry["status"] == "failed":
            retry_counts[name] += 1
        latest_status[name] = entry["status"]

    activities = [
        {
            "name": name,
            "status": latest_status[name],
            "retries": retry_counts[name],
        }
        for name in ACTIVITIES_IN_ORDER
    ]
    return {"activities": activities, "entries": entries[-200:]}


@app.get("/api/result")
def get_result():
    if not os.path.exists(FINAL_RESULT_PATH):
        return {"ready": False}
    with open(FINAL_RESULT_PATH) as f:
        result = json.load(f)
    return {"ready": True, "result": result}


@app.get("/api/image/{path:path}")
def get_image(path: str):
    full_path = os.path.abspath(os.path.join(DATA_DIR, "images", path))
    images_root = os.path.abspath(os.path.join(DATA_DIR, "images"))
    if not full_path.startswith(images_root) or not os.path.exists(full_path):
        return {"error": "not found"}
    return FileResponse(full_path)


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
