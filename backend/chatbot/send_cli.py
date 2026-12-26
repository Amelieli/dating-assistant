#!/usr/bin/env python3
"""Review-and-send Tinder replies in your voice.

    python -m backend.chatbot.send_cli              # pick a match, review, send
    python -m backend.chatbot.send_cli --list       # just list matches
    python -m backend.chatbot.send_cli --dry-run    # suggest, never send

Every send is confirmed interactively. Ctrl-C at any point sends nothing.
"""

import argparse
import sys
from typing import Dict, List, Optional

from . import tinder_send as ts


def ask(prompt: str) -> str:
    """Read a line, treating EOF (piped input / Ctrl-D) as a blank answer."""
    try:
        return input(prompt).strip()
    except EOFError:
        print()
        return ""


def choose(matches: List[Dict], name: Optional[str]) -> Optional[Dict]:
    """Pick a match by name, or interactively from the list."""
    if name:
        wanted = name.strip().lower()
        hits = [m for m in matches if (m.get("person") or {}).get("name", "").lower().startswith(wanted)]
        if not hits:
            print(f"No match found starting with {name!r}.")
            return None
        if len(hits) > 1:
            print(f"{len(hits)} matches start with {name!r} - be more specific:")
            for m in hits:
                print(f"  {ts.format_match(m)}")
            return None
        return hits[0]

    for index, match in enumerate(matches, start=1):
        print(f"{index:3}. {ts.format_match(match)}")

    raw = ask("\nPick a number (blank to quit): ")
    if not raw.isdigit() or not (1 <= int(raw) <= len(matches)):
        return None
    return matches[int(raw) - 1]


def review(replies: List[str]) -> Optional[str]:
    """Show candidates, take a pick or a custom message, and confirm it.

    Every path to a send goes through the same y/N prompt.
    """
    for index, text in enumerate(replies, start=1):
        print(f"  {index}. {text}")
    print("  e. write my own")
    print()

    raw = ask("Send which? (number / e / blank to cancel): ")
    if raw.lower() in ("e", "edit"):
        chosen = ask("Your message: ")
    elif raw.isdigit() and 1 <= int(raw) <= len(replies):
        chosen = replies[int(raw) - 1]
    else:
        return None

    if not chosen or ask(f'Send "{chosen}"? [y/N] ').lower() != "y":
        return None
    return chosen


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="list matches and exit")
    parser.add_argument("--name", help="match name prefix, skips the picker")
    parser.add_argument("--count", type=int, default=3, help="how many suggestions")
    parser.add_argument("--limit", type=int, default=30, help="how many matches to load")
    parser.add_argument("--dry-run", action="store_true", help="never actually send")
    args = parser.parse_args()

    matches = ts.fetch_matches(args.limit)
    if not matches:
        print("No matches found.")
        return 0

    if args.list:
        for match in matches:
            print(ts.format_match(match))
        return 0

    match = choose(matches, args.name)
    if not match:
        print("Nothing selected.")
        return 0

    person = (match.get("person") or {}).get("name", "?")
    turns = ts.build_history(match)
    print(f"\n=== {person} ===")
    for turn in turns[-6:]:
        print(f"  {'You ' if turn['is_from_me'] else 'Them'}: {turn['text']}")

    if not ts.awaits_reply(turns):
        print(f"\nYou sent the last message - nothing new from {person} to reply to.")
        return 0

    print("\nSuggestions:")
    replies = ts.suggest(match, count=args.count)
    text = review(replies)
    if not text:
        print("Cancelled - nothing sent.")
        return 0

    if args.dry_run:
        print(f"[dry-run] would send: {text}")
        return 0

    ts.send_message(match["id"], text)
    print(f"Sent to {person}: {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
