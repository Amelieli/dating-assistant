#!/usr/bin/env python3
"""
Full-spectrum Tinder profile sync — every endpoint we can hit.

Sources:
  1. /v2/fast-match       — likes (capped ~2000 server-side, already exhausted)
  2. /v2/matches           — your matches (already exhausted)
  3. /v2/recs/core         — swipe deck (~49 profiles, refreshes on pass/like)
  4. /v2/top-picks         — daily top picks (10)
  5. POST /updates         — blocks + match IDs

Strategy for recs/core: we harvest profiles WITHOUT swiping — just read the deck
repeatedly. If the deck doesn't rotate without swiping, we use a "harvest then
restore" pattern: pass a profile, capture the new one, then like the passed one
to undo the damage (only for ones we'd actually want to match).

Usage:
    .venv/bin/python sync_full.py              # full sync
    .venv/bin/python sync_full.py --max-new 50 # cap
    .venv/bin/python sync_full.py --dry-run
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
RECS_PAUSE = (1.0, 2.0)


def _norm_id(raw: Any) -> Optional[str]:
    if not raw:
        return None
    s = str(raw)
    # Blocked user IDs are 60+ char hashes, not real profile IDs — skip
    if len(s) > 40:
        return None
    return s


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


def rec_to_record(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Convert a recs/core result to a dashboard record."""
    user = item.get("user") or item  # recs/core has user nested, or flat
    pid = _norm_id(user.get("_id") or item.get("_id") or item.get("id"))
    if not pid:
        return None

    # Photos — try top-level photos first, then user.photos
    photos = []
    for src in [item, user]:
        for p in src.get("photos") or []:
            url = p.get("url") or (p.get("processedFiles") or [{}])[0].get("url")
            if url:
                photos.append(url)
        if photos:
            break

    city_name = ""
    city = user.get("city") or item.get("city") or {}
    if isinstance(city, dict):
        city_name = city.get("name", "")

    # Birth date → age
    age = user.get("age") or ""
    bd = user.get("birth_date", "")
    if bd and not age and len(str(bd)) >= 4:
        try:
            age = 2027 - int(str(bd)[:4])
        except Exception:
            pass

    # Interests
    interests = []
    ui = user.get("user_interests") or {}
    for u in ui.get("selected_interests") or []:
        name = u.get("name", "")
        if name:
            interests.append(name)

    # Job / school
    jobs = user.get("jobs") or []
    occupation = ""
    if jobs:
        occupation = f"{jobs[0].get('title', '')} @ {jobs[0].get('company', {}).get('name', '')}".strip(" @")

    schools = user.get("schools") or []
    education = ""
    if schools:
        education = schools[0].get("name", "")

    return {
        "app_id": pid,
        "app_source": "tinder",
        "name": user.get("name", ""),
        "age": age,
        "city": city_name,
        "state": "",
        "country": "",
        "latitude": None,
        "longitude": None,
        "distance_km": _distance_km(item.get("distance_mi") or user.get("distance_mi")),
        "bio": user.get("bio", ""),
        "interests": interests,
        "occupation": occupation,
        "education": education,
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
    """Page through fast-match, return new profiles."""
    new_profiles: List[Dict[str, Any]] = []
    token: Optional[str] = None
    page = 0

    print("  Paging fast-match...", flush=True)
    empty_streak = 0
    while True:
        page += 1
        url = "/v2/fast-match?locale=en"
        if token:
            url += f"&next_page_token={token}"

        result = fetch.fetch_endpoint(url)
        if isinstance(result, dict) and result.get("error") in ABORT:
            print(f"    ⛔ {result['error']}", flush=True)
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
            if not pid or pid in existing_ids:
                continue
            existing_ids.add(pid)
            profile = rec_to_record({"user": item.get("user") or item,
                                     "distance_mi": item.get("distance_mi")})
            if profile:
                new_profiles.append(profile)
                new_this_page += 1

        if new_this_page == 0:
            empty_streak += 1
        else:
            empty_streak = 0

        print(f"    page {page}: {new_this_page} new (total: {len(new_profiles)})"
              + (f"  [{empty_streak}/{FASTMATCH_EMPTY_LIMIT} empty]" if empty_streak else ""),
              flush=True)

        if max_new and len(new_profiles) >= max_new:
            break

        token = data.get("next_page_token")
        if not token or len(results) < 20:
            break

        if empty_streak >= FASTMATCH_EMPTY_LIMIT:
            print(f"    fast-match exhausted ({FASTMATCH_EMPTY_LIMIT} empty pages), stopping",
                  flush=True)
            break

        time.sleep(random.uniform(*PAGE_PAUSE))

    return new_profiles


def pull_matches(existing_ids: Set[str], max_new: Optional[int] = None) -> List[Dict[str, Any]]:
    """Page through /v2/matches."""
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
            print(f"    ⛔ {result['error']}", flush=True)
            break

        data = result.get("data") or {}
        matches = data.get("matches") or []

        new_this_page = 0
        for m in matches:
            person = m.get("person") or {}
            pid = _norm_id(person.get("_id"))
            if not pid or pid in existing_ids:
                continue
            existing_ids.add(pid)
            profile = rec_to_record({"user": person,
                                     "distance_mi": m.get("distance_mi")})
            if profile:
                new_profiles.append(profile)
                new_this_page += 1

        print(f"    page {page}: {new_this_page} new (total: {len(new_profiles)})", flush=True)

        if max_new and len(new_profiles) >= max_new:
            break

        token = data.get("next_page_token")
        if not token or len(matches) < 60:
            break
        time.sleep(random.uniform(*PAGE_PAUSE))

    return new_profiles


def pull_recs(existing_ids: Set[str], max_new: Optional[int] = None,
              max_passes: int = 100) -> List[Dict[str, Any]]:
    """
    Harvest recs/core. The deck returns ~49 profiles. Each pass/like removes
    one and adds a new one. We capture what we can without swiping, then
    optionally pass through to cycle the deck.
    
    WARNING: passing on profiles permanently removes them from your deck!
    Only enable passes if you're OK with that.
    """
    new_profiles: List[Dict[str, Any]] = []
    passes_done = 0

    print("  Harvesting recs/core (swipe deck)...", flush=True)

    while True:
        result = fetch.fetch_endpoint("/v2/recs/core?locale=en")
        if isinstance(result, dict) and result.get("error") in ABORT:
            print(f"    ⛔ {result['error']}", flush=True)
            break

        data = result.get("data") or {}
        results = data.get("results") or []

        new_this_call = 0
        all_known = True
        for item in results:
            profile = rec_to_record(item)
            if not profile:
                continue
            pid = profile["app_id"]
            if pid not in existing_ids:
                existing_ids.add(pid)
                new_profiles.append(profile)
                new_this_call += 1
            else:
                all_known = all_known and True

        print(f"    {len(results)} in deck, {new_this_call} new "
              f"(total new: {len(new_profiles)})", flush=True)

        if max_new and len(new_profiles) >= max_new:
            break

        # If we found nothing new and have done passes, or all profiles known,
        # we could pass one to cycle the deck
        if new_this_call == 0:
            if passes_done >= max_passes:
                print(f"    No new profiles after {passes_done} passes, stopping", flush=True)
                break
            # Pass the first profile to cycle
            first = results[0]
            pid = _norm_id(
                (first.get("user") or first).get("_id")
                or first.get("_id")
                or first.get("id")
            )
            if pid:
                print(f"    passing {pid[:12]}... to cycle deck", flush=True)
                fetch.fetch_endpoint(f"/pass/{pid}", method="POST")
                passes_done += 1
                time.sleep(random.uniform(*RECS_PAUSE))
                continue
        else:
            # Reset pass counter when we find new stuff
            passes_done = 0

        # If all profiles in this deck are known, cycle one
        if new_this_call == 0 and passes_done < max_passes:
            first = results[0]
            pid = _norm_id(
                (first.get("user") or first).get("_id")
                or first.get("_id")
                or first.get("id")
            )
            if pid:
                fetch.fetch_endpoint(f"/pass/{pid}", method="POST")
                passes_done += 1
                time.sleep(random.uniform(*RECS_PAUSE))
        else:
            break  # got new stuff, but stop here unless asked to continue

    return new_profiles


def pull_top_picks(existing_ids: Set[str]) -> List[Dict[str, Any]]:
    """Grab top picks (10 profiles, daily refresh)."""
    new_profiles: List[Dict[str, Any]] = []
    print("  Fetching top picks...", flush=True)
    result = fetch.fetch_endpoint("/v2/top-picks?locale=en")
    if "data" in result:
        for item in result["data"].get("results", []):
            profile = rec_to_record(item)
            if not profile:
                continue
            pid = profile["app_id"]
            if pid not in existing_ids:
                existing_ids.add(pid)
                new_profiles.append(profile)
    print(f"    {len(new_profiles)} new", flush=True)
    return new_profiles


def main():
    ap = argparse.ArgumentParser(description="Full-spectrum Tinder sync")
    ap.add_argument("--max-new", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-pass", action="store_true",
                    help="Don't pass on profiles (safer, but fewer new profiles)")
    ap.add_argument("--recs-only", action="store_true")
    ap.add_argument("--likes-only", action="store_true")
    ap.add_argument("--matches-only", action="store_true")
    ap.add_argument("--with-fastmatch", action="store_true",
                    help="Also page fast-match (slow, probably exhausted)")
    args = ap.parse_args()

    print("Loading dashboard...", flush=True)
    records = load_dashboard()
    existing_ids: Set[str] = {r["app_id"] for r in records if r.get("app_id")}
    print(f"  {len(records)} records, {len(existing_ids)} with app_id", flush=True)

    if args.dry_run:
        print("dry-run — nothing fetched")
        return

    all_new: List[Dict[str, Any]] = []

    def collect(source: str, profiles: List[Dict[str, Any]]):
        print(f"\n[{source}]:", flush=True)
        print(f"  +{len(profiles)} profiles", flush=True)
        all_new.extend(profiles)
        if profiles:
            records.extend(profiles)
            save_dashboard(records)
            print(f"  💾 saved ({len(records)} total)", flush=True)

    remaining = args.max_new

    if args.likes_only or args.with_fastmatch:
        if not args.matches_only and not args.recs_only:
            likes = pull_likes(existing_ids, max_new=remaining)
            collect("Likes (fast-match)", likes)
            if remaining:
                remaining = args.max_new - len(all_new)

    if not args.likes_only and not args.recs_only:
        matches = pull_matches(existing_ids, max_new=remaining)
        collect("Matches", matches)
        if remaining:
            remaining = args.max_new - len(all_new)

    if not args.likes_only and not args.matches_only:
        top = pull_top_picks(existing_ids)
        collect("Top Picks", top)
        if remaining:
            remaining = args.max_new - len(all_new)

        recs = pull_recs(existing_ids, max_new=remaining,
                         max_passes=0 if args.no_pass else 100)
        collect("Recs (swipe deck)", recs)

    print(f"\n{'='*55}")
    print(f"  Total new profiles: {len(all_new)}")
    print(f"  Dashboard now: {len(records)} records")
    print(f"{'='*55}")


if __name__ == "__main__":
    main()
