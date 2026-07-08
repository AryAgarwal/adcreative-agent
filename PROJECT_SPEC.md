# AdCreative Agent — Data-Grounded Storyboard Generator with Durable Orchestration

## 0. Purpose of this document

This is a build spec for Claude Code. It's a portfolio project built to accompany a job application for a **Founding Engineer (Full Stack / AI Video)** role at a company called **GetCrux**. Read this whole doc before writing any code — the "why" sections matter as much as the "what," because the goal is not just working code but code that demonstrates specific engineering judgment.

**Budget constraints: zero paid APIs, zero paid infra. Time budget: stretched but still a personal side-project scale (think: one long solo working session, not a sprint). Prefer working-but-scoped-down over incomplete-but-ambitious.**

---

## 1. Context: who GetCrux is and what they actually need

GetCrux (YC W24) is an "AI Creative Strategist" for performance marketing — they help ad teams (SoFi, Rocket Money, Rappi, Noom are customers) find winning patterns across ad creatives (100+ parameters: hooks, messaging, storyline, pacing, music) and generate the next winning ad. Current product = three agents: a Creative Analyzer (finds patterns in past ads), an Audience Analyzer (mines sentiment/objections), a Creative Generator (produces new creatives from those patterns).

**They are now hiring specifically to build an "agentic video editor":** prompt → finished ad that performs. Not just clip generation — an agent that decides what story to tell, what visuals to use, how to edit it, informed by real performance data. Their stated tech stack: **Python, Django, Temporal, Celery, Redis, RabbitMQ, AWS/GCP, React, LLMs.** They've publicly said (their own engineering blog/LinkedIn) that the real challenges in production LLM systems are: navigating unsemantic databases, aligning with company-specific context/rules, and optimizing cost of hosting/querying LLMs. Their job posting itself warns that what "seems elegant in a playground" becomes a different problem in production.

**The critical insight driving this project's design:** a naive version of this ("prompt Claude 3 times, chain the outputs, done") looks exactly like the "playground toy" their own job posting warns against. Two things separate a toy from something that demonstrates real engineering judgment:

1. **The creative-quality rubric must come from real ad data, not from an LLM grading its own homework.** GetCrux's actual moat is that their scoring comes from real spend/performance data across many campaigns — not vibes. A demo that has an LLM invent "hook_strength" out of nothing misses the point entirely.
2. **The pipeline must be a durably orchestrated workflow (matching their actual Temporal usage), not a linear script** — meaning it should survive a crash mid-run and resume from the last completed step without re-doing (and re-paying for) finished work.

This project exists to demonstrate both, using only free/local/open-source tools.

---

## 2. What we're building (one sentence)

A Temporal-orchestrated pipeline that: pulls a small sample of real public ads → extracts cheap creative-structure features from them (cuts, hook timing, on-screen text, audio energy) → derives a **data-grounded scoring rubric** from those features against a rough real-world performance proxy → generates 3 competing storyboard variants for a new ad brief (via LLM) → renders placeholder visuals for each shot (free image API) → scores all 3 variants against the **data-derived rubric** (not LLM opinion) → surfaces the winner and explains, with evidence, why the other two lost. All of it resumable if killed mid-run.

---

## 3. Explicit non-goals (do not build these — protects the time budget)

- No real video generation (no Kling/Veo/Runway — all paid). Static per-shot images are the deliverable.
- No cloud deployment. Runs entirely locally (Temporal dev server via Docker, or `temporalite`/`temporal server start-dev`, all local).
- No auth, no persistent database beyond Temporal's own local state + simple JSON/SQLite for the feature cache.
- No fine-tuning or model training. All "learning" from data is a simple weighted correlation, not ML training.
- No perfect scraping robustness. If Meta Ad Library scraping proves fragile, fall back fast to a small hand-curated seed set (see §5.1 fallback).
- No polished design system. The frontend is a functional demo surface, not a product launch.

---

## 4. Architecture

```
Temporal Workflow: AdCreativeWorkflow
  │
  ├─ Activity 1: scrape_reference_ads(category: str) -> List[AdSample]
  │     Pulls N (~15-20) real ads in a relevant category + a rough
  │     "performance proxy" signal per ad.
  │
  ├─ Activity 2: extract_creative_features(ads: List[AdSample]) -> List[AdFeatures]
  │     Per ad: hook-cut timing, on-screen text presence/timing,
  │     transcript + first-line framing, audio energy curve, cut frequency.
  │
  ├─ Activity 3: derive_rubric_weights(features, proxy) -> RubricWeights
  │     Simple correlation/regression: which features actually associate
  │     with the performance proxy in this sample? Output = weights, not vibes.
  │
  ├─ Activity 4: plan_shot_variants(brief: AdBrief) -> List[Storyboard]  (3 variants)
  │     LLM call (Claude) generates 3 structurally different storyboards
  │     (different hook angles) for the same brief.
  │
  ├─ Activity 5: generate_visuals(storyboards) -> List[StoryboardWithImages]
  │     Free image gen per shot (Pollinations.ai, no key required).
  │
  ├─ Activity 6: score_variants(storyboards, rubric_weights) -> List[ScoredStoryboard]
  │     Score each variant's shots against the DATA-DERIVED rubric from
  │     Activity 3 — not a fresh LLM opinion call.
  │
  └─ Activity 7: rank_and_present(scored) -> FinalResult
        Winner + full ranked list, each score traceable to which
        real-ad-derived feature drove it.
```

Each activity must be:
- **Independently retryable** (Temporal handles this natively — configure sane `RetryPolicy` per activity, especially around network calls).
- **Idempotent where possible** — e.g., cache scraped ads / extracted features to local JSON so re-running Activity 1 doesn't re-scrape if data already exists for that category.
- **Individually loggable** — the demo's core "wow" moment is killing the worker process after Activity 5 completes and showing the workflow resumes at Activity 6 on restart, without re-calling the LLM or re-generating images (i.e., no wasted spend/calls).

---

## 5. Stage-by-stage implementation detail

### 5.1 Activity 1 — `scrape_reference_ads`

**Primary approach:** Scrape Meta Ad Library (https://www.facebook.com/ads/library/) for a small category matching GetCrux's actual ICP — e.g., fintech/consumer subscription apps (search terms like "budgeting app", "subscription cancellation", "personal finance"). Meta Ad Library is publicly browsable without login for standard ads. Pull ~15-20 results. For each, capture:
  - video/creative media URL (if available) or the static creative
  - **"days active"/"started running on" date** as the rough performance proxy (assumption: advertisers keep winning ads live longer, kill losing ones fast — this is an imperfect proxy and must be **explicitly documented as such** in the README, not oversold)

**Fallback (use if scraping proves fragile within ~30-45 min of effort):** Hand-curate a small seed set of 15-20 real ads instead — e.g., pull known "case study" ads referenced publicly (Meta Business Case Studies, YouTube Ads Leaderboard, TikTok Creative Center's public "Top Ads" gallery, which is designed to be publicly browsable) and label them with a simple 1-5 manually-assigned performance tier based on what the case study says (e.g., "drove 2x CTR" = high tier). Document that this is a fallback and why. **Time-box the scraping attempt hard — do not let this eat the whole budget.**

Store results as JSON: `data/reference_ads.json` — `[{id, source_url, category, media_url_or_path, performance_proxy, proxy_type}]`.

### 5.2 Activity 2 — `extract_creative_features`

For each reference ad's video (download or use directly if URL, else use provided still/GIF), extract:
  - **Cut frequency / first-cut timing**: use `opencv-python` (frame-diff based scene-change detection is enough — no need for a trained shot-boundary model). Record time-of-first-cut and total cuts/second.
  - **On-screen text presence + timing**: `easyocr` (free, local, pip-installable) on sampled frames (e.g., every 0.5s) — record whether text appears in the first 2 seconds (hook signal) and total text density.
  - **Transcript + hook framing**: `faster-whisper` or `openai-whisper` (local, free, use the `tiny` or `base` model for speed) on the audio track. Extract just the first spoken line for hook classification.
  - **Audio energy curve**: `librosa` — RMS energy over time, useful for detecting pacing/intensity changes.

If a reference ad has no video (static image ad from Ad Library), degrade gracefully — extract only OCR text + treat as a single "shot" with no cut data. Don't let missing-data ads break the pipeline; log and skip feature types that don't apply.

Output: `data/features.json` — one `AdFeatures` record per ad with all fields above (nulls allowed for missing data).

### 5.3 Activity 3 — `derive_rubric_weights`

This is the step that MUST feel data-grounded, not decorative. With only ~15-20 samples, don't overbuild — a simple approach is legitimate and should be explicitly framed as "rough but real" in output:
  - For each numeric feature (first-cut-time, text-in-first-2s [boolean→0/1], cuts-per-second, text-density, audio-energy-variance), compute a simple correlation (Pearson, via `numpy`/`scipy`) against the performance proxy.
  - Convert correlations into normalized weights (e.g., min-max scale absolute correlation strength to sum to 1).
  - **Output must include the raw correlation numbers and sample size**, not just final weights — so the eventual UI can honestly show "based on N=18 ads, cut-in-first-1.5s correlated with proxy at r=0.42."
  - If sample size is too small for a feature to show any meaningful signal, say so in the output rather than forcing a confident-sounding weight — an honest "insufficient signal for X, defaulting to prior weight" is a better engineering signal than fake confidence.

Output: `data/rubric_weights.json`.

### 5.4 Activity 4 — `plan_shot_variants`

Use the Claude API (Anthropic) — this is the one LLM-dependent step, free tier or your own API key/credits, no extra cost beyond what you already have access to.

Input: an `AdBrief` (hardcode 1-2 sample briefs for the demo, e.g., "15s ad for a budgeting app targeting Gen-Z, tone: relatable financial anxiety → relief").

Prompt Claude to produce **3 structurally distinct storyboards** for the same brief — different hook angles (e.g., fear-based cold open, curiosity-based question, social-proof/testimonial cold open). Each storyboard = ordered list of shots, each shot with: `duration_seconds`, `visual_description`, `on_screen_text`, `voiceover_line`, `shot_type` (hook / problem / solution / proof / cta).

Force structured JSON output (system prompt instructs JSON-only, no prose, no markdown fences) so downstream parsing is trivial.

### 5.5 Activity 5 — `generate_visuals`

For each shot's `visual_description`, call **Pollinations.ai** image endpoint — free, no API key, simple GET request:
```
https://image.pollinations.ai/prompt/{url_encoded_prompt}
```
Download and save each image locally (`data/images/{storyboard_id}/{shot_index}.jpg`). Handle failures/timeouts gracefully with retries (Temporal's native retry policy on this activity is the right mechanism — configure it explicitly, don't hand-roll retry logic).

### 5.6 Activity 6 — `score_variants`

**Do not call an LLM here.** Score each storyboard's shots programmatically against `rubric_weights.json` from Activity 3:
  - hook shot's implied timing/type vs. what the rubric weighted highly
  - number of shots / implied pacing vs. what correlated with the proxy
  - on-screen text presence in early shots vs. weight
  - Any feature we can reasonably infer from the storyboard's own structured shot data (duration, shot_type, on_screen_text presence) should be scored against the corresponding weighted feature from Activity 3.

Produce a total weighted score per variant **and a per-feature breakdown with the rationale traced back to the real-ad correlation** (e.g., "text-in-hook: present. This feature had r=0.38 with performance proxy across reference sample → contributes +0.38 to score").

### 5.7 Activity 7 — `rank_and_present`

Sort variants by score. Output `FinalResult`: winner (full storyboard + images + score breakdown), and the two runners-up with their score breakdowns (so the rejection reasoning is visible, not hidden). Save as `data/final_result.json`.

---

## 6. Frontend (thin, functional, not decorative)

Single local page (plain HTML/JS + a lightweight Python server, e.g. FastAPI or Flask serving static + a couple of read endpoints — no need for React here given the time budget, that's an explicit scope cut). Two panels:

**Left panel — Workflow/Orchestration log.** Poll Temporal's workflow status (via the Temporal Python SDK client, or just tail a structured log file the workflow writes to) and show each activity's status: pending / running / completed / retried / resumed-from-here. This panel is the actual point of the project — it should visibly demonstrate that killing the worker mid-run and restarting resumes rather than restarts.

**Right panel — Storyboard result.** Three storyboard "filmstrips" (shot cards: image + on-screen text + voiceover line), winner visually promoted to top with its score breakdown and rationale, runners-up shown below with their scores/rationale too.

Keep styling minimal — clean, readable, not a design showcase. This is a systems/engineering demo, and the frontend's job is to make the pipeline's honesty legible, not to look like a launched product.

---

## 7. Tech stack (all free / open-source / local)

| Purpose | Tool |
|---|---|
| Orchestration | **Temporal** (self-hosted via `temporal server start-dev` — ships with the free Temporal CLI, no Docker even required, or `docker compose` if preferred) + `temporalio` Python SDK |
| LLM calls | Anthropic Claude API (existing access — used for shot planning only, one step) |
| Image generation | Pollinations.ai (`https://image.pollinations.ai/prompt/{prompt}` — free, no key) |
| Scene-cut detection | `opencv-python` |
| OCR (on-screen text) | `easyocr` |
| Transcription | `faster-whisper` (use `tiny`/`base` model for speed) |
| Audio analysis | `librosa` |
| Correlation/stats | `numpy`, `scipy` |
| Backend server | `FastAPI` (or Flask — pick whichever is faster to wire up) |
| Frontend | Plain HTML/CSS/JS — no framework needed |
| Data storage | Local JSON files + optionally SQLite if state gets unwieldy — no external DB |

Repos/docs worth pulling up while building:
- Temporal Python SDK: https://github.com/temporalio/sdk-python (docs: https://docs.temporal.io/dev-guide/python)
- Temporal local dev server: https://docs.temporal.io/cli — `temporal server start-dev` is the fastest path, no Docker needed
- faster-whisper: https://github.com/SYSTRAN/faster-whisper
- easyocr: https://github.com/JaidedAI/EasyOCR
- Pollinations API: https://pollinations.ai/ (no auth, direct GET requests)
- Meta Ad Library (public, browsable): https://www.facebook.com/ads/library/
- TikTok Creative Center Top Ads (public gallery, fallback source): https://ads.tiktok.com/business/creativecenter/inspiration/topads/pc/en

---

## 8. Build order (suggested sequence for Claude Code)

1. **Scaffold repo structure** (see §9) and get Temporal's local dev server running with a trivial "hello world" workflow first — prove the orchestration harness works before building real activities into it.
2. **Activity 1 + 2 together**: get the reference-ad data + feature extraction working standalone (as plain functions/scripts first, testable in isolation) before wiring into Temporal. Time-box the scraping attempt; fall back per §5.1 if needed.
3. **Activity 3**: derive rubric weights from whatever real feature data exists. Sanity-check the output makes intuitive sense (print correlations, eyeball them).
4. **Activity 4 + 5**: shot planning + image generation — these are the most "standard" LLM-app parts, should be fast.
5. **Activity 6 + 7**: scoring against the real rubric + ranking/output. This is where the "not an LLM grading itself" claim gets proven — test that scores actually trace back to Activity 3's numbers.
6. **Wire all activities into the actual Temporal workflow** with explicit retry policies per activity, and test the crash/resume behavior deliberately (kill the worker process mid-run, restart, confirm it resumes).
7. **Build the thin frontend** last — workflow log panel + storyboard panel.
8. **Write a README** that honestly documents: the performance-proxy assumption and its limitations, sample size caveats on the rubric, what was scoped out and why (§3), and instructions to reproduce (including the crash/resume demo, which should be an explicit README section: "To see the resume behavior: ...").

---

## 9. Suggested repo structure

```
adcreative-agent/
├── README.md                    # honest writeup, caveats, how to run, how to see the resume demo
├── PROJECT_SPEC.md              # this file
├── requirements.txt
├── data/
│   ├── reference_ads.json
│   ├── features.json
│   ├── rubric_weights.json
│   ├── images/
│   └── final_result.json
├── src/
│   ├── activities/
│   │   ├── scrape_reference_ads.py
│   │   ├── extract_creative_features.py
│   │   ├── derive_rubric_weights.py
│   │   ├── plan_shot_variants.py
│   │   ├── generate_visuals.py
│   │   ├── score_variants.py
│   │   └── rank_and_present.py
│   ├── workflow.py              # the Temporal AdCreativeWorkflow definition
│   ├── worker.py                # Temporal worker entrypoint
│   ├── run_workflow.py          # client script to kick off a workflow execution
│   └── models.py                # dataclasses: AdSample, AdFeatures, AdBrief, Storyboard, etc.
├── server/
│   ├── app.py                   # FastAPI serving the frontend + read endpoints for workflow status/results
│   └── static/
│       ├── index.html
│       ├── style.css
│       └── app.js
└── docs/
    └── DEMO_SCRIPT.md           # step-by-step: how to run the crash/resume demo for an interviewer
```

---

## 10. Definition of done

- [ ] `temporal server start-dev` + `python worker.py` + `python run_workflow.py` runs the full pipeline end to end on at least one ad brief.
- [ ] Reference ad data + extracted features are real (or honestly-labeled fallback data), not synthetic/invented.
- [ ] Rubric weights are derived from actual correlation numbers, with sample size and raw correlations visible in output — no hardcoded "hook_strength = 8/10" from an LLM's opinion anywhere in the scoring path.
- [ ] Killing the worker process after any activity completes and restarting it resumes from the correct next activity — demonstrated and documented in `docs/DEMO_SCRIPT.md`.
- [ ] Frontend shows both the workflow/activity log and the final storyboard ranking with traceable rationale.
- [ ] README honestly states all limitations (proxy quality, sample size, no real video gen, no cloud deploy) rather than overselling.
- [ ] Zero paid services used anywhere in the pipeline.

---

## 11. Tone for the eventual writeup/README

Be honest about what this is: a scoped, zero-budget prototype built to demonstrate a specific engineering point (data-grounded scoring + durable orchestration) relevant to a specific role, not a production system. Confidence should come from being clear-eyed about the tradeoffs, not from overstating what a 15-20-sample correlation proves. This honesty is itself part of the pitch.
