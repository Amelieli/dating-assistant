#!/usr/bin/env python3
"""Swipe right on everyone who already liked you, turning likes into matches.

Tinder's `/v2/recs/core` deck already contains many of the people sitting in
your likes inbox. A `POST /like/{user_id}` on any of them is an instant match,
because they have already swiped right on you.

This is deliberately conservative:
  * dry-run by default - nothing is sent unless you pass --commit
  * paced - a delay between likes, because burst-swiping is the classic
    automation signature that gets accounts banned
  * only likes people in your own likes inbox, never randoms from the deck
  * batch size is random (see swipe_config.py) and capped by the daily quota

Usage:
    python swipe_match_likes.py                  # dry run, show the plan
    python swipe_match_likes.py --commit         # actually send likes
    python swipe_match_likes.py --commit --count 12 --delay 4.0
"""

import argparse
import json
import random
import sys
import time
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple

import tinder_fetcher_v2 as fetch
import swipe_config as cfg


def load_like_ids(data_file=cfg.DATA_FILE) -> Set[str]:
    """IDs of everyone sitting in the likes-you inbox."""
    return cfg.load_like_ids(data_file)


def load_recs() -> List[Dict]:
    """Current recommendation deck."""
    response = fetch.fetch_endpoint("/v2/recs/core")
    if "error" in response:
        raise RuntimeError(f"Could not load recs: {response['error']}")
    return (response.get("data") or {}).get("results") or []


def build_plan(like_ids: Set[str], recs: List[Dict]) -> List[Dict]:
    """Recs that are also in the likes inbox - a right swipe is an instant match."""
    plan = []
    for card in recs:
        user = card.get("user") or {}
        user_id = user.get("_id")
        if user_id and user_id in like_ids:
            plan.append(
                {
                    "id": user_id,
                    "name": user.get("name"),
                    "age": cfg.age_from_birthdate(user.get("birth_date")),
                }
            )
    return plan


def like(user_id: str) -> Tuple[bool, Optional[bool]]:
    """POST /like/{id}. Returns (ok, matched)."""
    response = fetch.fetch_endpoint(f"/like/{user_id}", method="POST")
    if "error" in response:
        return False, None
    data = response.get("data") or response
    return True, bool(data.get("match"))


def pick_count(quota: int, batch_min: int = cfg.BATCH_MIN, batch_max: int = cfg.BATCH_MAX) -> int:
    """Random batch size, never exceeding what's left of today's quota."""
    return max(0, min(random.randint(batch_min, batch_max), quota))


def _swipe(plan: List[Dict], delay: Optional[float] = None) -> List[Dict]:
    """Send the likes, returning one result row per person.

    `delay` fixes the gap (handy for tests); with None we use the jittered
    pacing from swipe_config so the request pattern doesn't look machine-made.
    """
    results = []
    for index, person in enumerate(plan, start=1):
        ok, matched = like(person["id"])
        status = "MATCHED" if matched else ("liked" if ok else "FAILED")
        print(f"  [{index}/{len(plan)}] {person['name']}: {status}")
        results.append({**person, "ok": ok, "matched": matched})
        if index < len(plan):
            if delay is not None:
                wait = delay
            elif index % cfg.LONG_PAUSE_EVERY == 0:
                wait = cfg.long_pause()
            else:
                wait = cfg.next_delay()
            print(f"      ... waiting {wait}s")
            time.sleep(wait)
    return results


def _record(results: List[Dict], state: dict, today: str) -> dict:
    """Fold this run's outcome into scheduler state and persist it."""
    if state.get("date") != today:
        state = {"date": today, "sent": 0, "today": {}}
    sent = sum(1 for r in results if r["ok"])
    state["sent"] = int(state.get("sent", 0)) + sent
    state.setdefault("today", {})[datetime.now().strftime("%H:%M")] = sent
    cfg.save_state(state)
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", action="store_true", help="actually send likes")
    parser.add_argument(
        "--count", type=int, default=None,
        help=f"override batch size (default: random {cfg.BATCH_MIN}-{cfg.BATCH_MAX})",
    )
    parser.add_argument(
        "--delay", type=float, default=None,
        help="fixed seconds between likes (default: jittered 3-9s, with an occasional longer pause)",
    )
    args = parser.parse_args()

    today = datetime.now().strftime("%Y-%m-%d")
    state = cfg.load_state()
    quota = cfg.remaining_quota(state, today)
    count = args.count if args.count is not None else pick_count(quota)

    like_ids = load_like_ids()
    recs = load_recs()
    plan = build_plan(like_ids, recs)[:count]

    print(f"Likes inbox:      {len(like_ids)}")
    print(f"Current deck:     {len(recs)}")
    print(f"Daily quota left: {quota}/{cfg.DAILY_CAP}")
    print(f"This batch:       {count}  ({len(plan)} actionable, in both = instant match)")
    print()

    if not plan:
        print("Nothing to do - the deck has no overlap with your likes right now.")
        return 0

    for person in plan:
        print(f"  {str(person['name'])[:20]:20s} {person['age'] or '?':>3} {person['id']}")

    if not args.commit:
        print("\nDRY RUN - pass --commit to send these likes.")
        return 0

    print(f"\nSending {len(plan)} likes, {args.delay}s apart...\n")
    results = _swipe(plan, args.delay)

    matched = sum(1 for r in results if r["matched"])
    state = _record(results, state, today)
    print(f"\nDone. {matched} new matches from {len(results)} likes.")
    print(f"Likes sent today: {state['sent']}/{cfg.DAILY_CAP}")

    cfg.RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    cfg.RESULTS_FILE.write_text(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
