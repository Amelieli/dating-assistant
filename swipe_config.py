#!/usr/bin/env python3
"""Shared knobs and helpers for the swipe matcher and its scheduler.

Single source of truth: the swiper reads batch size from here, and the
scheduler reads both the schedule and the daily cap from here. Nothing else
hardcodes these numbers.
"""

import json
import random
from datetime import date, datetime, time
from pathlib import Path
from typing import List, Optional, Tuple

DATA_FILE = Path("data/tinder_full_data_LIVE.json")
RESULTS_FILE = Path("data/swipe_results.json")
STATE_FILE = Path("data/swipe_state.json")

# --- Batch sizing -------------------------------------------------------
# Each scheduled run picks a random count in this inclusive range.
BATCH_MIN = 20
BATCH_MAX = 40

# Hard ceiling on likes sent in one calendar day, summed across all batches.
DAILY_CAP = 120

# Seconds between individual likes inside a batch. We do not send on a
# metronome: each gap is redrawn from [DELAY_MIN, DELAY_MAX] and every few
# likes we take a longer pause, because that is what a thumb looks like.
DELAY_MIN = 3.0
DELAY_MAX = 9.0
LONG_PAUSE_EVERY = 6          # every Nth like, pause for a bit longer
LONG_PAUSE_RANGE = (35.0, 90.0)  # someone reading a profile / checking a match


def next_delay(rng: Optional[random.Random] = None) -> float:
    """Seconds to wait before the next like - jittered, not a metronome."""
    rng = rng or random
    return round(rng.uniform(DELAY_MIN, DELAY_MAX), 2)


def long_pause(rng: Optional[random.Random] = None) -> float:
    """Occasional longer pause, as if reading a profile."""
    rng = rng or random
    return round(rng.uniform(*LONG_PAUSE_RANGE), 2)

# --- Schedule (local time) ----------------------------------------------
# One batch fires at a random moment inside each window, re-drawn every day.
# The windows are the times the app actually gets opened by hand.
EARLY_MORNING = (time(6, 30), time(8, 0))
LUNCH = (time(12, 0), time(13, 0))
BEDTIME = (time(22, 30), time(23, 59))
ANY_TIME = (time(0, 0), time(23, 59))

WORKDAY_WINDOWS = [EARLY_MORNING, LUNCH, BEDTIME]
WEEKEND_WINDOWS = [LUNCH, BEDTIME]  # early mornings are a workday habit

# Days off, as inclusive (first, last) dates. Any time of day is normal then,
# so the usual number of batches is scattered across the whole day.
BREAKS = [(date(2026, 12, 25), date(2027, 1, 3))]


def windows_for(day: date) -> List[Tuple[time, time]]:
    """The time windows a batch may fire in on the given day."""
    if any(first <= day <= last for first, last in BREAKS):
        return [ANY_TIME] * len(WORKDAY_WINDOWS)
    return WORKDAY_WINDOWS if day.weekday() < 5 else WEEKEND_WINDOWS


def age_from_birthdate(birth_date: Optional[str]) -> Optional[int]:
    """Age in whole years from a Tinder birth_date string (YYYY-MM-DD...).

    Counts the birthday: subtracting years alone reads a year too old for
    everyone whose birthday has not come round yet.
    """
    try:
        born = datetime.strptime(str(birth_date)[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        return None
    today = datetime.now()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def load_like_ids(data_file: Path = DATA_FILE) -> set:
    """IDs of everyone sitting in the likes-you inbox."""
    payload = json.loads(data_file.read_text())
    return {
        entry["user"]["_id"]
        for entry in payload.get("likes_you", [])
        if (entry.get("user") or {}).get("_id")
    }


def load_state(state_file: Path = STATE_FILE) -> dict:
    """Scheduler state: {"date": "YYYY-MM-DD", "sent": N, "today": {...}}."""
    if state_file.exists():
        return json.loads(state_file.read_text())
    return {"date": "", "sent": 0, "today": {}}


def save_state(state: dict, state_file: Path = STATE_FILE) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state, indent=2))


def remaining_quota(state: dict, today: str, cap: int = DAILY_CAP) -> int:
    """How many likes are still allowed today, rolling over a new day."""
    if state.get("date") != today:
        return cap
    return max(0, cap - int(state.get("sent", 0)))
