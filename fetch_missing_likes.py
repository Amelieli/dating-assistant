#!/usr/bin/env python3
"""
Fetch missing Tinder likes and enrich dashboard_state.json.

- Pages through ALL likes (fast-match), stops at the first 401/429
- For each profile NOT already in dashboard, fetches /user/{id}
- Paced: 3-6s between profile fetches, 2-4s between like pages
- Resumable: writes after every successful profile fetch
- Reports progress every 10 new profiles

Usage:
    .venv/bin/python fetch_missing_likes.py              # full run
    .venv/bin/python fetch_missing_likes.py --max-new 50 # cap new profiles
    .venv/bin/python fetch_missing_likes.py --dry-run    # count only
"""

import argparse
import json
import os
import random
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tinder_fetcher_v2 as fetch

STATE_FILE = "data/dashboard_state.json"
ABORT = (401, 429)  # only these stop the whole run
SKIP_USER = (403,)      # /user/{id} blocked — keep stub data from fast-match
PAGE_PAUSE_RANGE = (2.0, 4.0)
PROFILE_PAUSE_RANGE = (1.5, 3.0)  # faster since we skip most /user calls
SAVE_EVERY = 10  # save after this many new profiles


def _norm_id(raw: Any) -> Optional[str]:
    if not raw:
        return None
    return str(raw)


def _distance_km(raw: Optional[float]) -> Optional[float]:
    if raw is None:
        return None
    return round(float(raw) * 1.60934, 1)


def load_dashboard() -> List[Dict[str, Any]]:
    with open(STATE_FILE) as f:
        return json.load(f)


def save_dashboard(records: List[Dict[str, Any]]) -> None:
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(records, f)
    os.replace(tmp, STATE_FILE)


def extract_like_profile(item: Dict[str, Any]) -> Dict[str, Any]:
    """Pull what we can from a fast-match item (user + distance_mi)."""
    user = item.get("user") or {}
    pid = _norm_id(user.get("_id") or item.get("_id") or item.get("id"))
    if not pid:
        return {}

    photos = []
    for p in user.get("photos") or []:
        url = p.get("url") or (p.get("processedFiles") or [{}])[0].get("url")
        if url:
            photos.append(url)

    return {
        "app_id": pid,
        "app_source": "tinder",
        "name": user.get("name", ""),
        "age": user.get("age") or user.get("birth_date_info", ""),
        "city": (user.get("city") or {}).get("name", "") if isinstance(user.get("city"), dict) else "",
        "distance_km": _distance_km(item.get("distance_mi")),
        "bio": "",
        "interests": [
            u.get("name", "") for u in (user.get("user_interests") or {}).get("selected_interests") or []
        ],
        "occupation": (user.get("jobs") or [{}])[0].get("title", "") if user.get("jobs") else "",
        "education": (
            (user.get("schools") or [{}])[0].get("name", "")
            if user.get("schools") else ""
        ),
        "photo_urls": photos,
        "drinks": "",
        "smokes": "",
        "drugs": None,
        "religion": None,
        "politics": None,
        "ethnicity": None,
        "height_cm": None,
        "latitude": None,
        "longitude": None,
        "country": "",
        "state": "",
    }


def enrich_from_user(record: Dict[str, Any], full: Dict[str, Any]) -> Dict[str, Any]:
    """Merge /user/{id} data into a dashboard record."""
    results = full.get("results") or {}
    if not results:
        return record

    # --- basic fields ---
    if results.get("name"):
        record["name"] = results["name"]
    if results.get("birth_date"):
        # "1990-05-15T00:00:00.000Z" → compute age
        bd = results["birth_date"][:10]
        try:
            parts = bd.split("-")
            age = 2027 - int(parts[0])  # rough, good enough
            record["age"] = age
        except Exception:
            pass

    bio = results.get("bio") or ""
    if bio:
        record["bio"] = bio

    # --- city / location ---
    city = results.get("city") or {}
    if isinstance(city, dict) and city.get("name"):
        record["city"] = city["name"]
        record["state"] = city.get("region", "")

    # --- distance ---
    if results.get("distance_mi") is not None:
        record["distance_km"] = _distance_km(results["distance_mi"])

    # --- job / school ---
    jobs = results.get("jobs") or []
    if jobs:
        record["occupation"] = f"{jobs[0].get('title', '')} @ {jobs[0].get('company', {}).get('name', '')}".strip(" @")
    schools = results.get("schools") or []
    if schools:
        record["education"] = schools[0].get("name", "")

    # --- photos ---
    photos = results.get("photos") or []
    if photos:
        urls = []
        for p in photos:
            url = p.get("url") or ""
            if url:
                urls.append(url)
        if urls:
            record["photo_urls"] = urls

    # --- interests ---
    interests = results.get("user_interests") or {}
    selected = interests.get("selected_interests") or []
    if selected:
        record["interests"] = [s.get("name", "") for s in selected]

    # --- lifestyle ---
    descriptors = results.get("descriptors") or []
    for d in descriptors:
        key = d.get("section", d.get("name", ""))
        choices = d.get("choice_selections") or []
        if not choices:
            continue
        val = choices[0].get("name", "")
        match key.lower():
            case "drinking" | "drinks":
                record["drinks"] = val
            case "smoking" | "smokes":
                record["smokes"] = val
            case "cannabis" | "drugs":
                record["drugs"] = val

    return record


def main():
    ap = argparse.ArgumentParser(
        description="Fetch missing Tinder likes and enrich dashboard"
    )
    ap.add_argument("--max-new", type=int, default=None,
                    help="Stop after this many new profiles")
    ap.add_argument("--dry-run", action="store_true",
                    help="Count what would be fetched, don't fetch")
    ap.add_argument("--no-enrich", action="store_true",
                    help="Skip /user/{id} calls — use fast-match data only (faster)")
    args = ap.parse_args()

    # ── Load state ──────────────────────────────────────────────
    print("Loading dashboard...")
    records = load_dashboard()
    existing_ids = {r["app_id"] for r in records if r.get("app_id")}
    print(f"  {len(records)} total, {len(existing_ids)} with app_id")

    if args.dry_run:
        print("\n[dry-run] Would page through likes and enrich missing ones.")
        return

    # ── Page through all likes ──────────────────────────────────
    new_profiles: List[Dict[str, Any]] = []
    seen_ids: set = set()
    token: Optional[str] = None
    page = 0

    print("\nPaging through likes...")

    while True:
        page += 1
        url = "/v2/fast-match?locale=en"
        if token:
            url += f"&next_page_token={token}"

        result = fetch.fetch_endpoint(url)
        if isinstance(result, dict) and result.get("error") in ABORT:
            print(f"  ⛔ Tinder returned {result['error']} — stopping pages")
            break

        data = result.get("data") or {}
        results = data.get("results") or []

        new_this_page = 0
        for item in results:
            pid = _norm_id(
                (item.get("user") or {}).get("_id")
                or item.get("_id")
                or item.get("id")
            )
            if not pid or pid in existing_ids or pid in seen_ids:
                continue
            seen_ids.add(pid)
            profile = extract_like_profile(item)
            if profile:
                new_profiles.append(profile)
                new_this_page += 1

        print(f"  Page {page}: {len(results)} results, {new_this_page} new "
              f"(total new so far: {len(new_profiles)})", flush=True)

        token = data.get("next_page_token")
        if not token or len(results) < 20:
            print("  No more pages")
            break

        if args.max_new and len(new_profiles) >= args.max_new:
            print(f"  Hit --max-new={args.max_new}, stopping")
            break

        time.sleep(random.uniform(*PAGE_PAUSE_RANGE))

    print(f"\nFound {len(new_profiles)} new likes to enrich")

    if not new_profiles:
        print("Nothing to do!")
        return

    if args.no_enrich:
        # Skip /user/{id} — just use data from the fast-match pages.
        # Append in batches so we don't lose work on interruption.
        for profile in new_profiles:
            records.append(profile)
            existing_ids.add(profile["app_id"])
        save_dashboard(records)
        print(f"\n{'='*55}")
        print(f"  Done! Dashboard now has {len(records)} records (+{len(new_profiles)})")
        print(f"  (fast-match data only, no /user enrichment)")
        print(f"{'='*55}")
        return

    # ── Enrich each new profile via /user/{id} ──────────────────
    print(f"\nEnriching profiles (one /user/{{id}} each, {PROFILE_PAUSE_RANGE[0]}-{PROFILE_PAUSE_RANGE[1]}s apart)...\n")

    enriched_count = 0
    skipped = 0
    for i, profile in enumerate(new_profiles):
        pid = profile["app_id"]

        print(f"  [{i+1}/{len(new_profiles)}] {profile.get('name', pid)}...", end=" ", flush=True)

        full = fetch.fetch_user_profile(pid)
        if isinstance(full, dict) and full.get("error") in ABORT:
            print(f"⛔ {full['error']} — stopping enrichment")
            break

        if isinstance(full, dict) and full.get("error") in SKIP_USER:
            # 403 = not a match, can't view full profile — keep stub
            skipped += 1
            print("(403 — using fast-match data)")
        elif full.get("results"):
            profile = enrich_from_user(profile, full)
            enriched_count += 1
            print("✓")
        else:
            skipped += 1
            print("(stub)")

        # Append to dashboard records
        records.append(profile)
        existing_ids.add(pid)

        # Save periodically
        if (enriched_count + skipped) % SAVE_EVERY == 0:
            save_dashboard(records)
            print(f"  💾 saved ({len(records)} total records)")

        if args.max_new and enriched_count >= args.max_new:
            break

        time.sleep(random.uniform(*PROFILE_PAUSE_RANGE))

    # ── Final save ──────────────────────────────────────────────
    save_dashboard(records)
    print(f"\n{'='*55}")
    print(f"  Done! Dashboard now has {len(records)} records (+{enriched_count + skipped})")
    print(f"  Enriched: {enriched_count}  Stubs: {skipped}")
    print(f"{'='*55}")


if __name__ == "__main__":
    main()
