"""Activity 1: scrape_reference_ads.

Per PROJECT_SPEC.md §5.1 fallback path: live Meta Ad Library scraping was
time-boxed and skipped (JS-rendered, actively anti-bot — not worth the
budget for a handful of samples). Instead this is a small, hand-curated,
individually-cited set of real ads with a documented performance claim,
manually translated into a 1-5 tier. This is explicitly an imperfect proxy
(see README) — not a substitute for real spend/performance data.

Every entry below was verified: the YouTube URL was checked against
YouTube's oembed endpoint to confirm it resolves to the claimed ad, and the
citation URL was independently fetched to confirm the performance claim it
states. Where the claim covers a campaign/channel rather than this single
creative, that is noted in `proxy_note`.
"""

import json
import os
import subprocess
import sys

from temporalio import activity

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from activity_log import logged_activity  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
REFERENCE_ADS_PATH = os.path.join(DATA_DIR, "reference_ads.json")
RAW_ADS_DIR = os.path.join(DATA_DIR, "raw_ads")

# Hand-curated, individually verified. tier 1 (weak/negative) .. 5 (strongest
# documented win). See README for full sourcing methodology and citations.
CURATED_ADS = [
    {
        "id": "doordash_all_the_ads",
        "brand": "DoorDash",
        "source_url": "https://www.youtube.com/watch?v=DTLM5o-9hYg",
        "category": "food_delivery",
        "tier": 5,
        "claim": "Won the Titanium Grand Prix at Cannes Lions 2024 (top honor for effective creative).",
        "citation_url": "https://adage.com/article/special-report-cannes-lions/titanium-grand-prix-doordash-all-ads-super-bowl-campaign/2566386/",
        "proxy_note": "Award recognizes the campaign; this video is the flagship creative.",
    },
    {
        "id": "grammarly_enhance_your_writing",
        "brand": "Grammarly",
        "source_url": "https://www.youtube.com/watch?v=MOo9iJ8RYWM",
        "category": "productivity_app",
        "tier": 4,
        "claim": "Ranked #1 on YouTube's official TrueView-for-Action Ads Leaderboard (2018).",
        "citation_url": "https://martech.org/grammarly-tops-youtubes-trueview-for-action-2018-leaderboard/",
        "proxy_note": "Real Google-published leaderboard rank; underlying raw metric not disclosed publicly.",
    },
    {
        "id": "temu_shop_like_a_billionaire",
        "brand": "Temu",
        "source_url": "https://www.youtube.com/watch?v=lhS5QZnqfvE",
        "category": "ecommerce_app",
        "tier": 4,
        "claim": "Harris Poll: 45% spike in app downloads after airing; +7% TV ad recall.",
        "citation_url": "https://theharrispoll.com/briefs/temu-a-repetitious-super-bowl-ad-sparks-consumer-interest/",
        "proxy_note": "Video sourced via third-party reupload, not brand's own channel.",
    },
    {
        "id": "venmo_everything_venmo_can_buy",
        "brand": "Venmo",
        "source_url": "https://www.youtube.com/watch?v=Mz8Cycwt6zU",
        "category": "fintech_payments",
        "tier": 4,
        "claim": "Zappi ad-testing: Sales Impact 84 / Brand Impact 86, top 20% of US finance ads tested.",
        "citation_url": "https://www.zappi.io/web/blog/admiration-feature-venmos-explore-the-everything-that-venmo-can-buy/",
        "proxy_note": "Creative name in citation matches this video's title exactly.",
    },
    {
        "id": "sofi_bad_banking_red_flags",
        "brand": "SoFi",
        "source_url": "https://www.youtube.com/watch?v=13vcicQqbM8",
        "category": "fintech_neobank",
        "tier": 3,
        "claim": "EDO: SoFi/Justin Herbert NFL work outperformed category NFL average by 179%.",
        "citation_url": "https://financialnarrative.org/news/1409710",
        "proxy_note": "Claim is at the campaign/season level, not confirmed for this exact single creative.",
    },
    {
        "id": "chime_youre_making_it",
        "brand": "Chime",
        "source_url": "https://www.youtube.com/watch?v=5yzDZoxq0M8",
        "category": "fintech_neobank",
        "tier": 3,
        "claim": "Growth agency case study: 155M+ views, Chime's highest referral month ever.",
        "citation_url": "https://growthcurve.co/the-playbook-that-fueled-12-million-users-for-chime",
        "proxy_note": "Sourced from an agency's own case study, not an independent measurement firm.",
    },
    {
        "id": "rocket_money_dave_tv",
        "brand": "Rocket Money",
        "source_url": "https://www.youtube.com/watch?v=k9y2cmOx6Z4",
        "category": "fintech_subscription",
        "tier": 2,
        "claim": "Apple Ads success story: 17% ROAS increase, 5x install increase on top keywords.",
        "citation_url": "https://ads.apple.com/app-store/success-stories/rocket-money",
        "proxy_note": "Claim is about Apple Search Ads performance, a different channel than this TV spot; video is a non-official reupload.",
    },
    {
        "id": "robinhood_we_are_all_investors",
        "brand": "Robinhood",
        "source_url": "https://www.youtube.com/watch?v=pmdozXl4T4E",
        "category": "fintech_trading",
        "tier": 1,
        "claim": "Documented negative reception: 483 dislikes vs 19 likes, comments disabled amid GameStop backlash.",
        "citation_url": "https://www.cbsnews.com/amp/news/robinhood-super-bowl-commercial/",
        "proxy_note": "Deliberate low-tier/cautionary example: concrete cost + concrete negative engagement signal.",
    },
    {
        "id": "klarna_smoooth_dogg",
        "brand": "Klarna",
        "source_url": "https://www.youtube.com/watch?v=7ddukahLR3g",
        "category": "fintech_bnpl",
        "tier": 1,
        "claim": "Culturally notable campaign (Snoop Dogg becomes a Klarna shareholder); no quantified performance number found.",
        "citation_url": "https://www.klarna.com/international/press/snoop-dogg-becomes-a-shareholder-in-klarna-and-transforms-into-smoooth-dogg/",
        "proxy_note": "No concrete performance metric available; tiered low by default in absence of evidence, not because it under-performed.",
    },
]


def _download_video(url: str, dest_path: str) -> bool:
    if os.path.exists(dest_path):
        return True
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "yt_dlp",
                "-f",
                "mp4[height<=480]/mp4/best[height<=480]/best",
                "-o",
                dest_path,
                url,
            ],
            check=True,
            capture_output=True,
            timeout=180,
        )
        return os.path.exists(dest_path)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        print(f"[scrape_reference_ads] download failed for {url}: {e}", file=sys.stderr)
        return False


def scrape_reference_ads_impl(category: str = "fintech_and_adjacent") -> list:
    """Core logic, callable standalone (no Temporal context required).

    `category` is accepted to match the spec's activity signature, but the
    curated set below is fixed rather than filtered per-call — see README
    for why (small hand-verified sample, not a live category-scoped scrape).
    """
    print(f"[scrape_reference_ads] category requested: {category} (curated set is fixed, see docstring)")
    os.makedirs(DATA_DIR, exist_ok=True)

    # data/*.json is checked into the repo as evidence of a real run, but
    # data/raw_ads/*.mp4 is gitignored (large binaries) — so a fresh clone
    # has reference_ads.json claiming videos exist that aren't actually on
    # disk. Re-verify per-ad rather than trusting the JSON blob wholesale,
    # so a fresh clone silently re-downloads what's missing instead of
    # silently degrading every ad to "static, no video" in Activity 2.
    existing_by_id = {}
    if os.path.exists(REFERENCE_ADS_PATH):
        with open(REFERENCE_ADS_PATH) as f:
            for row in json.load(f):
                existing_by_id[row["id"]] = row

    results = []
    for ad in CURATED_ADS:
        relative_filename = f"{ad['id']}.mp4"
        absolute_video_path = os.path.join(RAW_ADS_DIR, relative_filename)

        cached = existing_by_id.get(ad["id"])
        if cached and cached.get("has_local_video") and os.path.exists(os.path.join(RAW_ADS_DIR, cached.get("media_url_or_path", ""))):
            print(f"[scrape_reference_ads] cache hit: {ad['id']}")
            results.append(cached)
            continue

        ok = _download_video(ad["source_url"], absolute_video_path)
        results.append(
            {
                "id": ad["id"],
                "brand": ad["brand"],
                "source_url": ad["source_url"],
                "category": ad["category"],
                # Stored relative to data/raw_ads/ (not absolute) so this
                # JSON is portable across machines — raw_ads/*.mp4 itself is
                # gitignored, and the per-ad existence check above (against
                # THIS machine's RAW_ADS_DIR) is what actually decides
                # whether a re-download is needed, not this string.
                "media_url_or_path": relative_filename if ok else ad["source_url"],
                "has_local_video": ok,
                "performance_proxy": ad["tier"],
                "proxy_type": "manual_case_study_tier_1_to_5",
                "proxy_claim": ad["claim"],
                "proxy_citation_url": ad["citation_url"],
                "proxy_note": ad["proxy_note"],
            }
        )
        print(f"[scrape_reference_ads] {ad['id']}: video={'ok' if ok else 'FAILED, will fall back to OCR/static handling'}")

    with open(REFERENCE_ADS_PATH, "w") as f:
        json.dump(results, f, indent=2)

    return results


@activity.defn
@logged_activity("scrape_reference_ads")
def scrape_reference_ads(category: str = "fintech_and_adjacent") -> list:
    return scrape_reference_ads_impl(category)


if __name__ == "__main__":
    ads = scrape_reference_ads_impl()
    print(f"\n{len(ads)} reference ads ready in {REFERENCE_ADS_PATH}")
