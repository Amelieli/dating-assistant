#!/usr/bin/env python3
"""Irregular-interval swipe matcher, firing inside the user's own usage windows.

Runs forever, sleeping until the next slot and then kicking off
`swipe_match_likes.py` for a random-sized batch. One slot is drawn at a random
moment inside each window `swipe_config.windows_for(day)` returns, so the times
live in swipe_config.py and there is exactly one place to edit them.

The swipe runs as a child process, not an import: a hung Tinder request can
never wedge the scheduler, and Ctrl-C stops the loop cleanly.

Usage:
    python swipe_scheduler.py            # run in foreground
    python swipe_scheduler.py --dry-run  # show the next week of slots, do not run
"""

import argparse
import random
import subprocess
import sys
import time
from datetime import datetime, timedelta
from typing import Iterator, List, Optional, Tuple

import swipe_config as cfg

STAGGER_SECONDS = 90  # gap between concurrent-ish runs, so batches never overlap in time
HERE = cfg.Path(__file__).resolve().parent


def slot_in(day: datetime, window: Tuple, rng: random.Random) -> datetime:
    """A random moment inside one window on the given day.

    Windows never cross midnight, so a slot cannot land in the next day's
    bucket and get fired twice.
    """
    start, end = (datetime.combine(day.date(), edge) for edge in window)
    return start + timedelta(seconds=rng.randint(0, int((end - start).total_seconds())))


def slots_for_day(day: datetime, rng: random.Random) -> List[datetime]:
    """All trigger datetimes for one calendar day, sorted."""
    return sorted(slot_in(day, window, rng) for window in cfg.windows_for(day.date()))


def upcoming(start: datetime, rng: random.Random) -> Iterator[datetime]:
    """Endless stream of future slots, day by day."""
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    while True:
        for slot in slots_for_day(day, rng):
            if slot > start:
                yield slot
        day += timedelta(days=1)


def run_batch() -> Tuple[int, int]:
    """Fire one swipe batch. Returns (returncode, batch size chosen by the child)."""
    batch = random.randint(cfg.BATCH_MIN, cfg.BATCH_MAX)
    print(f"  -> batch of {batch}", flush=True)
    proc = subprocess.run(
        [sys.executable, "swipe_match_likes.py", "--commit", "--count", str(batch)],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    tail = (proc.stdout or proc.stderr or "").strip().splitlines()[-3:]
    for line in tail:
        print(f"   {line}", flush=True)
    return proc.returncode, batch


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print upcoming slots and exit")
    args = parser.parse_args()

    rng = random.Random()  # seeded fresh each start, so restarts do not replay the same jitter
    stream = upcoming(datetime.now(), rng)

    if args.dry_run:
        print(f"Next slots (batch {cfg.BATCH_MIN}-{cfg.BATCH_MAX}, cap {cfg.DAILY_CAP}/day):")
        for _ in range(12):
            print(f"  {next(stream):%a %b %d %H:%M}")
        return 0

    print(f"Scheduler up. Batch {cfg.BATCH_MIN}-{cfg.BATCH_MAX}, cap {cfg.DAILY_CAP}/day.", flush=True)
    try:
        while True:
            slot = next(stream)
            wait = (slot - datetime.now()).total_seconds()
            if wait > 0:
                print(f"Next swipe: {slot:%a %b %d %H:%M}  (sleeping {wait / 3600:.1f}h)", flush=True)
                time.sleep(wait)
            print(f"[{datetime.now():%Y-%m-%d %H:%M}] firing slot {slot:%H:%M}", flush=True)
            code, _size = run_batch()
            if code != 0:
                print(f"   batch exited {code}", flush=True)
            time.sleep(STAGGER_SECONDS)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
