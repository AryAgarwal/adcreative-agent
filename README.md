# AdCreative Agent

A Temporal-orchestrated pipeline that samples real ads, derives a data-grounded creative-quality rubric from them, generates 3 competing storyboards for an ad brief via an LLM, scores them against that rubric (not an LLM's opinion), and explains — with evidence — why the winner won.

Built as a portfolio project for a Founding Engineer (Full Stack / AI Video) application to [GetCrux](https://www.getcrux.com). See `PROJECT_SPEC.md` for the full build spec this repo follows. Zero paid APIs or infra: the pipeline runs entirely on the Gemini API's free tier plus other free services (Pollinations.ai for images).

**Note on the spec deviation:** `PROJECT_SPEC.md` specifies the Anthropic Claude API for Activity 4. This repo uses Google's Gemini API instead — a deliberate swap, not an oversight. Gemini's API has a genuinely free, ongoing tier (no credit card, no expiring trial credit), which fits the project's zero-paid-services constraint more directly than Anthropic's paid-by-default API. GetCrux's own stated stack lists "LLMs" generically, not a specific vendor, so this doesn't compromise the pitch.

## Why it's built this way

A naive "prompt Claude 3 times, chain the outputs" demo would be exactly the kind of playground toy GetCrux's own engineering blog warns against. Two things this project does instead:

1. **The scoring rubric comes from real ad data, not an LLM grading its own homework.** Activity 3 computes real Pearson correlations between extracted creative features (cut timing, on-screen text, audio energy) and a performance proxy, across a small real-ad sample. Activity 6 scores storyboards against those correlations — no LLM call in the scoring path at all.
2. **The pipeline is durably orchestrated via Temporal**, matching GetCrux's actual stack. Kill the worker process mid-run, restart it, and it resumes at the correct next activity — no re-running (and re-paying for) completed LLM calls or image generation. See "See the crash/resume demo" below.

## Honest limitations — read this before trusting any number in the output

- **The performance proxy is not real spend/performance data.** It's a manually assigned 1-5 tier derived from a documented case-study claim (award recognition, a third-party ad-testing score, a press-reported lift number, or — in one case — a documented negative outcome) for each of 9 real ads. This is explicitly the fallback path from the spec (§5.1), not the primary "scrape Meta Ad Library" path — that was skipped as a deliberate time-budget decision (see below), not attempted and abandoned.
- **n=9, not 15-20.** The spec's target sample size was 15-20 ads; only 9 could be sourced with both a verified downloadable video and a verified, specific performance claim (see `data/reference_ads.json` for citations). Correlations at n=9 are directional at best — every one has p > 0.05. The rubric output says this explicitly (`data/rubric_weights.json` → `caveat`), and the frontend surfaces the same caveat next to the results. Treat the weights as "a rough, real-data-grounded starting point," not a validated model.
- **The reference sample skews fintech-adjacent, not purely fintech.** DoorDash, Grammarly, and Temu are in the sample alongside Venmo, SoFi, Chime, Rocket Money, Robinhood, and Klarna, because those were the ads with both a real video and a verifiable claim. Documented in `reference_ads.json`.
- **No real video generation.** Shots are illustrated with free Pollinations.ai still images, not video. This is explicitly scoped out (§3) — a real "agentic video editor" is the job GetCrux is hiring for, not something a zero-budget side project can responsibly claim to have built.
- **No cloud deployment.** Everything runs locally: local Temporal dev server, local JSON files, local venv.
- **Meta Ad Library scraping was skipped outright**, not attempted and abandoned. It's JS-rendered and actively anti-bot; a real attempt would have burned the whole time budget on scraping infrastructure instead of the actual pipeline. The spec explicitly allows time-boxing this and falling back (§5.1) — this project used that allowance from the start.
- **Storyboard generation uses Gemini 2.5 Flash, not a top-tier reasoning model.** This was a deliberate zero-cost choice (see below) — Flash is a fast, lightweight model, not Gemini's most capable tier. For a company whose product is creative strategy, it's worth being explicit that swapping in a stronger model (Gemini 2.5 Pro, or the originally-specified Claude) is a one-line model-string change in `plan_shot_variants.py`, not an architectural one — the rest of the pipeline (rubric derivation, scoring, ranking) is completely independent of which model generates the storyboards.

## Architecture

```
AdCreativeWorkflow (Temporal)
  1. scrape_reference_ads      — curated real-ad dataset (see honesty note above)
  2. extract_creative_features — opencv cuts, easyocr text, faster-whisper transcript, librosa audio energy
  3. derive_rubric_weights     — Pearson correlation vs. performance proxy → weights
  4. plan_shot_variants        — Gemini generates 3 structurally distinct storyboards (the only LLM call)
  5. generate_visuals          — Pollinations.ai stills, one per shot
  6. score_variants            — scores storyboards against the Activity 3 rubric — no LLM call
  7. rank_and_present          — winner + runners-up with full traceable rationale
```

Each activity is independently retryable (Temporal `RetryPolicy` per activity — see `src/workflow.py`) and idempotent where it matters: Activity 1 caches to `data/reference_ads.json`, Activity 2 checkpoints per-ad into `data/features.json` (so a crash mid-batch loses at most one ad's work), Activity 5 skips images already on disk.

### A real bug this surfaced

All 7 activities are plain `def`, not `async def`, and the worker runs them via a `ThreadPoolExecutor` (`activity_executor=` in `src/worker.py`). That's not stylistic — it's a fix for a real failure hit during development: `extract_creative_features` calls opencv/EasyOCR/faster-whisper/librosa synchronously and takes several minutes across 9 ads. Defined as `async def` and called directly, that blocking work froze Temporal's asyncio event loop for the activity's entire runtime, which meant `activity.heartbeat()` calls were recorded in-process but never actually transmitted to the server — the network send needs the same event loop the blocking code was holding hostage. The result: a spurious heartbeat timeout that failed the whole workflow, even though the activity was, by its own logic, heartbeating throughout. Moving blocking activities onto a real OS thread pool keeps the event loop free to flush heartbeats. This is a good example of the exact class of thing the spec calls out: something that looks fine in a quick script (`await blocking_call()`) breaks in a durably-orchestrated production system in a way that's easy to misdiagnose as "the pipeline is just slow."

### Picking a Gemini model was also empirical, not assumed

`plan_shot_variants.py` uses `gemini-2.5-flash` specifically, chosen by actually testing candidates against the live API rather than picking a name from documentation: `gemini-2.0-flash` returned a hard `429` with `limit: 0` for this key's free tier (zero quota, not throttled — a different failure than rate-limiting), and the `gemini-flash-latest` alias intermittently returned `503`/`504` (model overloaded) during testing. `gemini-2.5-flash` was the one that responded reliably. The lesson: for a free-tier API, "which exact model name actually works right now" is itself something worth verifying against the real service rather than trusting a model card.

## Setup

```bash
brew install temporal ffmpeg
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
cp .env.example .env   # then set GEMINI_API_KEY in it, or export it directly
```

Get a free Gemini API key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey). Everything through Activity 3 (rubric derivation) runs with **no API key at all** — only Activity 4 (`plan_shot_variants`) needs `GEMINI_API_KEY`. `worker.py` loads `.env` from the repo root automatically via `python-dotenv`; exporting the variable directly also works and takes precedence.

### What's already computed and checked into this repo

`data/reference_ads.json`, `data/features.json`, `data/rubric_weights.json`, `data/storyboards.json`, and `data/final_result.json` are committed as evidence that the **entire pipeline has actually been run end to end against real data** — a real Gemini call produced the storyboards in `storyboards.json`, and `final_result.json` is a real winner-vs-runners-up ranking with scores traced back to the real correlations in `rubric_weights.json`. `data/raw_ads/*.mp4` (downloaded videos) and `data/images/*.jpg` (generated stills) are gitignored (large binaries), so a fresh clone won't have those specific files.

This means: on a fresh clone, Activity 1 checks each ad's video file individually and re-downloads only what's actually missing (see `scrape_reference_ads.py` — it doesn't just trust the JSON blob), Activity 2/3 cache-hit instantly on the committed `features.json`/`rubric_weights.json`, and Activity 5 re-downloads only the specific images missing from `data/images/`. **To force a genuinely fresh run** (e.g., to verify the pipeline yourself rather than trust the committed output): delete the relevant `data/*.json` file(s) — deleting `features.json` alone forces a real several-minute OpenCV/EasyOCR/whisper/librosa recompute; deleting `storyboards.json` forces a fresh Gemini call on the next run.

## Running the full pipeline

Three terminals, from the repo root:

```bash
# 1. Temporal dev server
temporal server start-dev

# 2. Worker (registers the workflow + all 7 activities)
export GEMINI_API_KEY=...
cd src && ../venv/bin/python worker.py

# 3. Kick off a run
cd src && ../venv/bin/python run_workflow.py --fresh
```

Then, optionally, the frontend:

```bash
./venv/bin/python -m uvicorn server.app:app --port 8000
# open http://localhost:8000
```

The left panel shows live activity status (pending/running/done/error); the right panel shows the winning storyboard and both runners-up once `rank_and_present` completes, each with a score breakdown traced back to the real correlation that drove it.

## See the crash/resume demo

This is the actual point of the project. Full walkthrough: `docs/DEMO_SCRIPT.md`.

Short version: start a run, wait for an activity to complete (or kill mid-activity — checkpointed activities resume without redoing finished sub-units), `kill -9` the worker process, restart it, and watch the workflow continue from the correct next step. Verified during development: killing the worker mid-`extract_creative_features` (after ad 1 of 9 was mid-processing) and restarting resumed processing without ever re-invoking the already-completed `scrape_reference_ads` activity, and without redoing the ads already checkpointed to `features.json`.

## What was scoped out, and why

Per `PROJECT_SPEC.md` §3 — a zero-budget, one-session portfolio project needs hard cuts:

- No real video generation, no cloud deployment, no auth, no ML training (all "learning" here is a Pearson correlation, not a trained model), no scraping robustness effort, no polished design system. The frontend is a functional demo surface, not a product.

## Repo layout

See `PROJECT_SPEC.md` §9 for the intended structure; this repo follows it with one deliberate deviation: no `src/models.py` dataclasses module. Every activity exchanges plain dicts/lists, which Temporal's JSON data converter serializes natively — a separate dataclass layer would have added a translation step at every activity boundary without adding real type safety, so it was cut rather than left in half-wired.
