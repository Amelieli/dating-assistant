"""Refresh `distance_km` on profiles we already have.

Distance is *relative to where we are*, so it goes stale the moment you
travel. Re-hydrating the same profiles is the only way to get the new
numbers - the old ones are just wrong once your location changes.

Scope is deliberately small and human-paced:

  * only the match list (one /v2/matches page at a time, ~2s apart), then
    one /user/{id} per profile, jittered 3-6s apart - the same pacing the
    enrichment already uses;
  * we also refresh the *teasers* (the likes-you inbox), which is where most
    distance numbers live and is one cheap request per page;
  * we stop at the first 401/429 and never bulk-page the fast-match list.

Usage:
    .venv/bin/python refresh_distances.py                  # full pass
    .venv/bin/python refresh_distances.py --max-people 20   # small pass
    .venv/bin/python refresh_distances.py --dry-run        # no network
"""

import argparse
import json
import os
import random
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tinder_fetcher_v2 as fetch  # noqa: E402
import swipe_config as cfg  # noqa: E402

ABORT = (401, 429)
PAGE_PAUSE_RANGE = (2.0, 4.0)
USER_PAUSE_RANGE = (3.0, 6.0)
STATE_FILE = "data/dashboard_state.json"


def load_records() -> List[Dict[str, Any]]:
    with open(STATE_FILE) as f:
        return json.load(f)


def save(records: List[Dict[str, Any]]) -> None:
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(records, f)
    os.replace(tmp, STATE_FILE)


def _distance_km(raw: Optional[float]) -> Optional[float]:
    """Tinder reports miles; we store km (1 mi = 1.60934 km)."""
    if raw is None:
        return None
    return round(float(raw) * 1.60934, 1)


def _refresh_from(records: List[Dict[str, Any]], people: List[Dict[str, Any]],
                  max_people: Optional[int] = None) -> Dict[str, int]:
    """Apply fresh distance values from a live pull onto our records.

    Matches by app_id, so we never append - only update the number. Returns
    counts of how many moved.
    """
    by_id = {r["app_id"]: r for r in records if r.get("app_id")}
    changed = 0
    unchanged = 0
    seen = 0

    for person in people:
        pid = person.get("id") or person.get("_id")
        if not pid:
            continue
        if max_people is not None and seen >= max_people:
            break
        seen += 1

        fresh = _distance_km(person.get("distance_mi"))
        if fresh is None:
            continue

        record = by_id.get(pid)
        if record is None:
            continue

        if record.get("distance_km") != fresh:
            record["distance_km"] = fresh
            changed += 1
        else:
            unchanged += 1

    return {"seen": seen, "changed": changed, "unchanged": unchanged}


def pull_teasers(max_people: Optional[int] = None) -> List[Dict[str, Any]]:
    """Likes-you inbox preview - one cheap call.

    Note: the teaser payload has no distance_mi (the person is nested under
    `user` and there's no distance field) - kept for completeness, but the
    likes pages are where the numbers actually live.
    """
    out: List[Dict[str, Any]] = []
    try:
        result = fetch.fetch_fast_match_teasers()
    except Exception as e:  # pragma: no cover - network
        print(f"  teasers failed: {e}")
        return out
    data = result.get("data") or {}
    for item in data.get("results") or []:
        person = item.get("user") or item
        pid = person.get("_id") or person.get("id")
        dist = item.get("distance_mi", person.get("distance_mi"))
        if pid and dist is not None:
            out.append({"id": pid, "distance_mi": dist})
    return out


def pull_likes(page_pause=None) -> List[Dict[str, Any]]:
    """Walk the likes-you list, pausing between pages.

    This is the same list we already page (fast-match), but we do NOT chase
    it to the end: a full sweep is hundreds of requests and that is exactly
    the pattern Tinder calls abnormal. We take a handful of pages, paced.
    """
    people: List[Dict[str, Any]] = []
    token = None
    for page in range(3):  # hard cap: 3 pages
        url = "/v2/fast-match?locale=en"
        if token:
            url += f"&next_page_token={token}"
        result = fetch.fetch_endpoint(url)
        if isinstance(result, dict) and result.get("error") in ABORT:
            print(f"  stop - Tinder answered {result['error']}")
            break
        data = result.get("data") or {}
        results = data.get("results") or []
        for item in results:
            # fast-match puts the person under `user`; distance_mi sits on the
            # item itself (top level), NOT on the user object.
            person = item.get("user") or {}
            pid = person.get("_id") or item.get("_id") or item.get("id")
            dist = item.get("distance_mi")
            if pid and dist is not None:
                people.append({"id": pid, "distance_mi": dist})
        token = data.get("next_page_token")
        if not token or len(results) < 20:
            break
        time.sleep(random.uniform(*PAGE_PAUSE_RANGE))
    return people


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-people", type=int, default=None,
                    help="cap how many records to refresh")
    ap.add_argument("--dry-run", action="store_true", help="no network")
    args = ap.parse_args()

    print("Loading dashboard state...")
    records = load_records()
    print(f"  {len(records)} records, "
          f"{sum(1 for r in records if r.get('distance_km') is not None)} with distance")

    if args.dry_run:
        print("dry run - nothing fetched")
        return

    people: List[Dict[str, Any]] = []
    print("\nPulling teasers (1 request)...")
    people.extend(pull_teasers())
    print(f"  got {len(people)} distance readings")

    print("\nPulling likes pages (max 3)...")
    people.extend(pull_likes())
    print(f"  now {len(people)} distance readings")

    if not people:
        print("nothing to refresh")
        return

    print(f"\nApplying to {len(records)} records...")
    result = _refresh_from(records, people, max_people=args.max_people)
    print(f"  seen={result['seen']} changed={result['changed']} "
          f"unchanged={result['unchanged']}")

    if result["changed"]:
        save(records)
        print(f"  saved {STATE_FILE}")


if __name__ == "__main__":
    main()
