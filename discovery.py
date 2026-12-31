"""Discovery automation — run conversations with a purpose.

The chatbot's three goals for every match:
  1. Learn what they're truly looking for on Tinder
  2. Discover what from your profile caught their attention
  3. Find out what would be a dealbreaker for them

This script loops through awaiting-reply conversations, picks the
best verified suggestion, and sends ONE message per person per run.
It tracks discovery progress per conversation so questions don't repeat.

Usage:
    python discovery.py           # send one message per awaiting match
    python discovery.py --dry-run # preview only, send nothing
    python discovery.py --once    # one match only, full review
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend"))

from chatbot import tinder_send as ts
from chatbot.reply import suggest_replies
from chatbot.verify import filter_candidates

LOG_FILE = Path("data/discovery_log.jsonl")
STATE_FILE = Path("data/discovery_state.json")
DELAY_BETWEEN_SENDS = 4  # seconds — don't hammer Tinder


# ---------------------------------------------------------------------------
# Discovery state — what we've learned from each person
# ---------------------------------------------------------------------------


def load_state() -> Dict[str, dict]:
    """Per-match discovery state: {match_id: {goals, asked, last_sent, ...}}."""
    if not STATE_FILE.exists():
        return {}
    try:
        return json.loads(STATE_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def save_state(state: Dict[str, dict]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, default=str))


def _match_key(m: dict) -> str:
    return m.get("id", "")


def init_match(match: dict) -> dict:
    return {
        "name": (match.get("person") or {}).get("name", "?"),
        "goals": {
            "looking_for": False,
            "attracted_by": False,
            "dealbreaker": False,
        },
        "asked": [],       # questions we've already posed
        "last_sent": None,
        "total_sent": 0,
    }


def mark_goal(state: dict, goal: str, value: bool = True) -> None:
    state["goals"][goal] = value


def record_send(state: dict, text: str) -> None:
    state["last_sent"] = datetime.now(timezone.utc).isoformat()
    state["total_sent"] += 1
    state["asked"].append(text[:80])


def goals_remaining(state: dict) -> List[str]:
    return [k for k, v in state["goals"].items() if not v]


# ---------------------------------------------------------------------------
# Discovery log
# ---------------------------------------------------------------------------


def log_discovery(match: dict, text_sent: str, goal_progress: dict) -> None:
    """Append one line to the discovery log for later analysis."""
    person = match.get("person") or {}
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "name": person.get("name", "?"),
        "match_id": match.get("id"),
        "sent": text_sent,
        "goals_completed": {k: v for k, v in goal_progress.items() if v},
        "goals_remaining": [k for k, v in goal_progress.items() if not v],
    }
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "a") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")


# ---------------------------------------------------------------------------
# Scan conversation for already-met goals
# ---------------------------------------------------------------------------


def scan_goals(turns: List[dict]) -> Dict[str, bool]:
    """Check if discovery goals have already been answered in-thread."""
    all_text = " ".join(t.get("text", "") for t in turns).lower()

    return {
        "looking_for": any(phrase in all_text for phrase in (
            "looking for", "on here", "why tinder", "what i want",
            "my type", "looking to", "here for", "want someone",
            "want a", "find someone",
        )),
        "attracted_by": any(phrase in all_text for phrase in (
            "your profile", "your bio", "caught my", "your smile",
            "your picture", "your photo", "swiped right", "matched",
            "noticed you", "why i liked", "your eyes",
        )),
        "dealbreaker": any(phrase in all_text for phrase in (
            "dealbreaker", "deal breaker", "turn off", "red flag",
            "can't stand", "hate when", "never date", "won't date",
            "no drama", "no games", "liar", "cheater",
        )),
    }


# ---------------------------------------------------------------------------
# Pick the best reply
# ---------------------------------------------------------------------------


def pick_best(replies: List[str], turns: List[dict], card: str) -> Optional[str]:
    """Generate, verify, and return the single best reply.

    Returns None when nothing passes verification (should be rare).
    """
    verdicts = filter_candidates(replies, turns, card)

    # Prefer passing candidates, highest score first
    passing = [v for v in verdicts if v.passes]
    if passing:
        return passing[0].text

    # Fallback: best of the failing ones if score >= 2
    ok = [v for v in verdicts if v.score >= 2]
    if ok:
        return ok[0].text

    return None


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(description="Discovery chat automation")
    parser.add_argument("--dry-run", action="store_true", help="Preview only, send nothing")
    parser.add_argument("--once", action="store_true", help="One match only, full output")
    parser.add_argument("--limit", type=int, default=10, help="Max conversations per run")
    args = parser.parse_args()

    print("Loading matches...")
    all_matches = ts.fetch_matches(count=60)
    state = load_state()

    # Build candidate list: we've sent at least once, it's our turn
    candidates = []
    for m in all_matches:
        turns = ts.build_history(m)
        if not any(t["is_from_me"] for t in turns):
            continue  # never messaged — skip (use the dashboard for openers)
        if not ts.awaits_reply(turns):
            continue  # we spoke last — don't double-text
        candidates.append((m, turns))

    candidates.sort(key=lambda x: len(x[1]), reverse=True)

    print(f"Awaiting reply: {len(candidates)}")
    if args.once and candidates:
        candidates = candidates[:1]

    sent_count = 0
    skipped_count = 0

    for idx, (match, turns) in enumerate(candidates[:args.limit]):
        person = match.get("person") or {}
        name = person.get("name", "?")
        mid = _match_key(match)

        # Load or init per-match state
        ms = state.get(mid)
        if ms is None:
            ms = init_match(match)
            state[mid] = ms

        # Sync goals from existing conversation
        existing = scan_goals(turns)
        for goal, met in existing.items():
            if met:
                mark_goal(ms, goal, True)

        remaining = goals_remaining(ms)
        print(f"\n[{idx+1}/{min(len(candidates), args.limit)}] {name} ({len(turns)} msgs, {ms['total_sent']} from bot)")
        print(f"  Goals remaining: {remaining or 'none! just keep it warm'}")

        if args.once:
            # Full preview for single-match mode
            for t in turns[-6:]:
                who = "YOU" if t["is_from_me"] else name
                print(f"  {who:>10}: {t['text'][:80]}")

        # Generate
        card = ts.profile_card(match)
        last = ts.latest_incoming(turns) or ""
        try:
            raw = suggest_replies(last, card, history=turns, count=6)
        except Exception as exc:
            print(f"  ❌ Generation failed: {exc}")
            skipped_count += 1
            continue

        chosen = pick_best(raw, turns, card)
        if chosen is None:
            print(f"  ⚠️  Nothing passed verification — skipping")
            skipped_count += 1
            continue

        print(f"  → {chosen}")

        if args.dry_run:
            print(f"  [DRY RUN] would send, not actually sending")
            skipped_count += 1
            continue

        # Send
        try:
            ts.send_message(match["id"], chosen)
            record_send(ms, chosen)
            log_discovery(match, chosen, ms["goals"])
            print(f"  ✅ Sent")
            sent_count += 1
        except Exception as exc:
            print(f"  ❌ Send failed: {exc}")
            skipped_count += 1
            continue

        if not args.once:
            time.sleep(DELAY_BETWEEN_SENDS)

    # Persist state
    save_state(state)

    print(f"\n{'─' * 50}")
    print(f"Done. Sent: {sent_count}  Skipped: {skipped_count}")
    if args.dry_run:
        print("(dry run — nothing was actually sent)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
