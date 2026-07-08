"""Activity 2: extract_creative_features.

Per PROJECT_SPEC.md §5.2. For each reference ad, extracts:
  - cut frequency / first-cut timing (opencv, frame-diff scene-change)
  - on-screen text presence/timing (easyocr, sampled frames)
  - first spoken line (faster-whisper, tiny model)
  - audio energy variance (librosa RMS)

Static/no-video ads degrade gracefully: whatever features don't apply are
left null and recorded in `skipped_features`, rather than breaking the
pipeline. Checkpoints per-ad into features.json so a crash/retry doesn't
redo already-processed ads.
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from activity_log import logged_activity  # noqa: E402

import cv2
import librosa
import numpy as np
from temporalio import activity

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
REFERENCE_ADS_PATH = os.path.join(DATA_DIR, "reference_ads.json")
FEATURES_PATH = os.path.join(DATA_DIR, "features.json")
RAW_ADS_DIR = os.path.join(DATA_DIR, "raw_ads")

OCR_SAMPLE_INTERVAL_S = 0.5
HOOK_WINDOW_S = 2.0
CUT_DIFF_THRESHOLD = 35.0  # mean abs pixel diff (0-255 grayscale) to call a cut

_ocr_reader = None
_whisper_model = None


def _get_ocr_reader():
    global _ocr_reader
    if _ocr_reader is None:
        import easyocr

        print("[extract_creative_features] loading EasyOCR reader (first call only)...")
        _ocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False)
    return _ocr_reader


def _get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel

        print("[extract_creative_features] loading faster-whisper tiny model (first call only)...")
        _whisper_model = WhisperModel("tiny", device="cpu", compute_type="int8")
    return _whisper_model


def _maybe_heartbeat(detail: str):
    try:
        activity.heartbeat(detail)
    except RuntimeError:
        pass  # not running inside a Temporal activity context (standalone script)


def _detect_cuts(video_path: str):
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    prev_gray = None
    cut_times = []
    frame_idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        small = cv2.resize(frame, (160, 90))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        if prev_gray is not None:
            diff = float(np.mean(cv2.absdiff(gray, prev_gray)))
            if diff > CUT_DIFF_THRESHOLD:
                cut_times.append(frame_idx / fps)
        prev_gray = gray
        frame_idx += 1
    cap.release()
    duration_s = frame_idx / fps if fps else 0.0
    return cut_times, duration_s


def _sample_frames(video_path: str, interval_s: float):
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, int(round(fps * interval_s)))
    frames = []  # (timestamp_s, frame)
    frame_idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if frame_idx % step == 0:
            frames.append((frame_idx / fps, frame))
        frame_idx += 1
    cap.release()
    return frames


def _ocr_text_timeline(video_path: str):
    reader = _get_ocr_reader()
    frames = _sample_frames(video_path, OCR_SAMPLE_INTERVAL_S)
    text_present_at = []
    for ts, frame in frames:
        try:
            detections = reader.readtext(frame, detail=1)
        except Exception as e:
            print(f"[extract_creative_features] OCR failed on frame at {ts:.1f}s: {e}", file=sys.stderr)
            detections = []
        has_text = any(conf > 0.4 for (_bbox, _text, conf) in detections)
        text_present_at.append((ts, has_text))
    return text_present_at


def _transcribe_first_line(video_path: str):
    model = _get_whisper_model()
    segments, _info = model.transcribe(video_path, beam_size=1, vad_filter=True)
    for seg in segments:
        text = seg.text.strip()
        if text:
            return text
    return None


def _audio_energy_variance(video_path: str):
    y, _sr = librosa.load(video_path, sr=16000, mono=True)
    if y.size == 0:
        return None
    rms = librosa.feature.rms(y=y)[0]
    return float(np.var(rms))


def extract_features_for_ad(ad: dict) -> dict:
    ad_id = ad["id"]
    # media_url_or_path is stored relative to RAW_ADS_DIR (see
    # scrape_reference_ads.py) so reference_ads.json stays portable across
    # machines; resolve it to an absolute path here before touching disk.
    video_path = os.path.join(RAW_ADS_DIR, ad.get("media_url_or_path", "")) if ad.get("has_local_video") else ""
    has_video = bool(ad.get("has_local_video")) and os.path.exists(video_path)
    features = {
        "ad_id": ad_id,
        "has_video": has_video,
        "first_cut_time_s": None,
        "cuts_per_second": None,
        "text_in_first_2s": None,
        "text_density": None,
        "first_line_transcript": None,
        "audio_energy_variance": None,
        "skipped_features": [],
    }

    if not has_video:
        features["skipped_features"] = ["cuts", "text", "transcript", "audio_energy"]
        print(f"[extract_creative_features] {ad_id}: no video available, treating as static single-shot ad")
        return features

    try:
        cut_times, duration_s = _detect_cuts(video_path)
        features["first_cut_time_s"] = cut_times[0] if cut_times else None
        features["cuts_per_second"] = (len(cut_times) / duration_s) if duration_s > 0 else None
    except Exception as e:
        features["skipped_features"].append("cuts")
        print(f"[extract_creative_features] {ad_id}: cut detection failed: {e}", file=sys.stderr)
    _maybe_heartbeat(f"{ad_id}: cuts done")

    try:
        timeline = _ocr_text_timeline(video_path)
        features["text_in_first_2s"] = any(has_text for ts, has_text in timeline if ts <= HOOK_WINDOW_S)
        features["text_density"] = (
            sum(1 for _ts, has_text in timeline if has_text) / len(timeline) if timeline else None
        )
    except Exception as e:
        features["skipped_features"].append("text")
        print(f"[extract_creative_features] {ad_id}: OCR failed: {e}", file=sys.stderr)
    _maybe_heartbeat(f"{ad_id}: ocr done")

    try:
        features["first_line_transcript"] = _transcribe_first_line(video_path)
    except Exception as e:
        features["skipped_features"].append("transcript")
        print(f"[extract_creative_features] {ad_id}: transcription failed: {e}", file=sys.stderr)
    _maybe_heartbeat(f"{ad_id}: transcript done")

    try:
        features["audio_energy_variance"] = _audio_energy_variance(video_path)
    except Exception as e:
        features["skipped_features"].append("audio_energy")
        print(f"[extract_creative_features] {ad_id}: audio energy failed: {e}", file=sys.stderr)
    _maybe_heartbeat(f"{ad_id}: audio done")

    return features


def extract_creative_features_impl(ads: list = None) -> list:
    """Core logic, callable standalone. Checkpoints per-ad into features.json."""
    os.makedirs(DATA_DIR, exist_ok=True)

    if ads is None:
        with open(REFERENCE_ADS_PATH) as f:
            ads = json.load(f)

    existing = {}
    if os.path.exists(FEATURES_PATH):
        with open(FEATURES_PATH) as f:
            for row in json.load(f):
                existing[row["ad_id"]] = row

    for ad in ads:
        if ad["id"] in existing:
            print(f"[extract_creative_features] cache hit: {ad['id']}")
            continue
        print(f"[extract_creative_features] processing {ad['id']}...")
        features = extract_features_for_ad(ad)
        existing[ad["id"]] = features
        # Write after every ad so a crash mid-batch loses at most one ad's work.
        with open(FEATURES_PATH, "w") as f:
            json.dump(list(existing.values()), f, indent=2)

    return list(existing.values())


@activity.defn
@logged_activity("extract_creative_features")
def extract_creative_features(ads: list = None) -> list:
    return extract_creative_features_impl(ads)


if __name__ == "__main__":
    feats = extract_creative_features_impl()
    print(f"\n{len(feats)} feature records ready in {FEATURES_PATH}")
