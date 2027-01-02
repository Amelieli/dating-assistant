#!/usr/bin/env python3
"""
Full Tinder sync: likes + matches → dashboard_state.json.

- Pages through BOTH fast-match (likes) and /v2/matches
- Merges into dashboard_state.json, skipping duplicates
- Paced and resumable

Usage:
    .venv/bin/python sync_dashboard.py              # full sync
    .venv/bin/python sync_dashboard.py --max-new 50 # cap
    .venv/bin/python sync_dashboard.py --dry-run    # count only
"""

import argparse
import json
import os
import random
import sys
import time
from typing import Any, Dict, List, Optional, Set

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tinder_fetcher_v2 as fetch

STATE_FILE = "data/dashboard_state.json"
ABORT = (401, 429)
PAGE_PAUSE = (2.0, 4.0)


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


def fastmatch_to_record(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Convert a fast-match result item to a dashboard record."""
    user = item.get("user") or {}
    pid = _norm_id(user.get("_id") or item.get("_id") or item.get("id"))
    if not pid:
        return None

    photos = []
    for p in user.get("photos") or []:
        url = p.get("url") or (p.get("processedFiles") or [{}])[0].get("url")
        if url:
            photos.append(url)

    city_name = ""
    city = user.get("city") or {}
    if isinstance(city, dict):
        city_name = city.get("name", "")

    return {
        "app_id": pid,
        "app_source": "tinder",
        "name": user.get("name", ""),
        "age": user.get("age") or "",
        "city": city_name,
        "state": "",
        "country": "",
        "latitude": None,
        "longitude": None,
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
    }


def match_to_record(match: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Convert a match object to a dashboard record."""
    person = match.get("person") or {}
    pid = _norm_id(person.get("_id"))
    if not pid:
        return None

    photos = []
    for p in person.get("photos") or []:
        url = p.get("url") or (p.get("processedFiles") or [{}])[0].get("url")
        if url:
            photos.append(url)

    # birth_date → age
    age = ""
    bd = person.get("birth_date", "")
    if bd and len(str(bd)) >= 4:
        try:
            age = 2027 - int(str(bd)[:4])
        except Exception:
            age = ""

    return {
        "app_id": pid,
        "app_source": "tinder",
        "name": person.get("name", ""),
        "age": age,
        "city": (person.get("city") or {}).get("name", "") if isinstance(person.get("city"), dict) else "",
        "state": "",
        "country": "",
        "latitude": None,
        "longitude": None,
        "distance_km": _distance_km(person.get("distance_mi") or match.get("distance_mi")),
        "bio": person.get("bio", ""),
        "interests": [
            u.get("name", "") for u in (person.get("user_interests") or {}).get("selected_interests") or []
        ],
        "occupation": (person.get("jobs") or [{}])[0].get("title", "") if person.get("jobs") else "",
        "education": (
            (person.get("schools") or [{}])[0].get("name", "")
            if person.get("schools") else ""
        ),
        "photo_urls": photos,
        "drinks": "",
        "smokes": "",
        "drugs": None,
        "religion": None,
        "politics": None,
        "ethnicity": None,
        "height_cm": None,
    }


def pull_likes(existing_ids: Set[str], max_new: Optional[int] = None) -> List[Dict[str, Any]]:
    """Page through fast-match, return new profiles not in existing_ids."""
    new_profiles: List[Dict[str, Any]] = []
    token: Optional[str] = None
    page = 0

    print("  Paging fast-match (likes)...", flush=True)
    while True:
        page += 1
        url = "/v2/fast-match?locale=en"
        if token:
            url += f"&next_page_token={token}"

        result = fetch.fetch_endpoint(url)
        if isinstance(result, dict) and result.get("error") in ABORT:
            print(f"    ⛔ {result['error']} — stopping", flush=True)
            break

        data = result.get("data") or {}
        results = data.get("results") or []

        new_this_page = 0
        for item in results:
            profile = fastmatch_to_record(item)
            if not profile:
                continue
            pid = profile["app_id"]
            if pid in existing_ids:
                continue
            existing_ids.add(pid)
            new_profiles.append(profile)
            new_this_page += 1

        print(f"    Page {page}: {len(results)} items, {new_this_page} new "
              f"(total: {len(new_profiles)})", flush=True)

        if max_new and len(new_profiles) >= max_new:
            print(f"    Hit --max-new={max_new}, stopping", flush=True)
            break

        token = data.get("next_page_token")
        if not token or len(results) < 20:
            break

        time.sleep(random.uniform(*PAGE_PAUSE))

    return new_profiles


def pull_matches(existing_ids: Set[str], max_new: Optional[int] = None) -> List[Dict[str, Any]]:
    """Page through /v2/matches, return new profiles not in existing_ids."""
    new_profiles: List[Dict[str, Any]] = []
    token: Optional[str] = None
    page = 0

    print("  Paging matches...", flush=True)
    while True:
        page += 1
        url = "/v2/matches?count=60"
        if token:
            url += f"&page_token={token}"

        result = fetch.fetch_endpoint(url)
        if isinstance(result, dict) and result.get("error") in ABORT:
            print(f"    ⛔ {result['error']} — stopping", flush=True)
            break

        data = result.get("data") or {}
        matches = data.get("matches") or []

        new_this_page = 0
        for m in matches:
            profile = match_to_record(m)
            if not profile:
                continue
            pid = profile["app_id"]
            if pid in existing_ids:
                continue
            existing_ids.add(pid)
            new_profiles.append(profile)
            new_this_page += 1

        print(f"    Page {page}: {len(matches)} matches, {new_this_page} new "
              f"(total: {len(new_profiles)})", flush=True)

        if max_new and len(new_profiles) >= max_new:
            print(f"    Hit --max-new={max_new}, stopping", flush=True)
            break

        token = data.get("next_page_token")
        if not token or len(matches) < 60:
            break

        time.sleep(random.uniform(*PAGE_PAUSE))

    return new_profiles


def main():
    ap = argparse.ArgumentParser(description="Full Tinder → dashboard sync")
    ap.add_argument("--max-new", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--matches-only", action="store_true",
                    help="Only pull matches (skip fast-match likes)")
    ap.add_argument("--likes-only", action="store_true",
                    help="Only pull likes (skip matches)")
    args = ap.parse_args()

    print("Loading dashboard...", flush=True)
    records = load_dashboard()
    existing_ids: Set[str] = {r["app_id"] for r in records if r.get("app_id")}
    print(f"  {len(records)} records, {len(existing_ids)} with app_id", flush=True)

    if args.dry_run:
        print("dry-run — nothing fetched")
        return

    # Pull from both sources
    new_likes = []
    new_matches = []

    if not args.matches_only:
        print("\n[1/2] Likes:", flush=True)
        new_likes = pull_likes(existing_ids, max_new=args.max_new)

    if not args.likes_only:
        remaining = None
        if args.max_new:
            remaining = args.max_new - len(new_likes)
        print("\n[2/2] Matches:", flush=True)
        new_matches = pull_matches(existing_ids, max_new=remaining)

    all_new = new_likes + new_matches
    print(f"\n{'='*50}")
    print(f"  New from likes:   {len(new_likes)}")
    print(f"  New from matches: {len(new_matches)}")
    print(f"  Total new:        {len(all_new)}")
    print(f"{'='*50}")

    if not all_new:
        print("\nNothing to add — dashboard is up to date!")
        return

    records.extend(all_new)
    save_dashboard(records)
    print(f"\n✅  Saved! Dashboard now has {len(records)} records.")


if __name__ == "__main__":
    main()
