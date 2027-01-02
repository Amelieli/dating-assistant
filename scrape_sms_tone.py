#!/usr/bin/env python3
"""Scrape YOUR outgoing text messages to learn your conversational tone.

Reads the macOS Messages database read-only and extracts messages *you* sent,
so the chatbot persona can be grounded in how you actually write rather than
in a generic "be sassy" instruction.

The database is locked by macOS TCC. Grant Full Disk Access to the terminal (or
the process running this script) or the copy below will be silently empty.

Usage:
    python scrape_sms_tone.py                     # all 1:1 outgoing messages
    python scrape_sms_tone.py --contact +1555... # designate specific contacts
    python scrape_sms_tone.py --limit 500        # most recent N
"""

import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

MESSAGES_DB = Path.home() / "Library" / "Messages" / "chat.db"
APPLE_EPOCH_OFFSET = 978307200  # 2001-01-01 in unix seconds


def copy_database(source: Path = MESSAGES_DB) -> Path:
    """Copy chat.db somewhere writable so we never lock or touch the live DB."""
    if not source.exists():
        raise FileNotFoundError(f"Messages database not found at {source}")

    target = Path(tempfile.mkdtemp(prefix="sms_tone_")) / "chat.db"
    shutil.copy2(source, target)

    # TCC blocks the read without surfacing an error; the copy just comes out empty.
    if target.stat().st_size == 0:
        raise PermissionError(
            "Copied chat.db is 0 bytes - macOS Full Disk Access is blocking the read.\n"
            "Fix: System Settings > Privacy & Security > Full Disk Access > add your terminal."
        )
    return target


def fetch_outgoing(
    db_path: Path, contact: Optional[str] = None, limit: Optional[int] = None
) -> List[Dict]:
    """Return messages sent by the user, optionally filtered to one handle."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    # Only 1:1 chats (group_list_type IS NULL) - group banter is not a good
    # tone reference for a dating app.
    query = """
        SELECT m.text        AS text,
               m.date        AS date,
               h.id          AS handle,
               c.chat_identifier AS chat_id
        FROM message m
        JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
        JOIN chat c               ON c.ROWID = cmj.chat_id
        LEFT JOIN handle h        ON h.ROWID = m.handle_id
        WHERE m.is_from_me = 1
          AND m.text IS NOT NULL
          AND length(trim(m.text)) > 0
          AND c.group_list_type IS NULL
    """
    params: List = []
    if contact:
        query += " AND h.id = ?"
        params.append(contact)
    query += " ORDER BY m.date DESC"
    if limit:
        query += " LIMIT ?"
        params.append(limit)

    rows = conn.execute(query, params).fetchall()
    conn.close()

    return [
        {
            "text": row["text"],
            "handle": row["handle"] or "unknown",
            "date": row["date"],
        }
        for row in rows
    ]


def summarise(messages: List[Dict]) -> Dict:
    """Cheap style statistics the persona prompt can quote directly."""
    texts = [m["text"] for m in messages]
    if not texts:
        return {"count": 0}

    lengths = [len(t) for t in texts]
    lower = [t.lower() for t in texts]
    return {
        "count": len(texts),
        "avg_length": round(sum(lengths) / len(lengths), 1),
        "median_length": sorted(lengths)[len(lengths) // 2],
        "uses_emoji_pct": round(100 * sum(1 for t in texts if any(ord(c) > 0x2100 for c in t)) / len(texts), 1),
        "uses_lowercase_start_pct": round(100 * sum(1 for t in texts if t[:1].islower()) / len(texts), 1),
        "uses_exclamation_pct": round(100 * sum(1 for t in texts if "!" in t) / len(texts), 1),
        "asks_question_pct": round(100 * sum(1 for t in texts if "?" in t) / len(texts), 1),
        "says_lol_pct": round(100 * sum(1 for t in lower if "lol" in t or "haha" in t) / len(texts), 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contact", action="append", help="limit to this handle (repeatable)")
    parser.add_argument("--limit", type=int, help="most recent N messages")
    parser.add_argument("--out", default="data/sms_tone.json")
    args = parser.parse_args()

    try:
        db = copy_database()
    except (FileNotFoundError, PermissionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    contacts = args.contact or [None]
    collected: List[Dict] = []
    for contact in contacts:
        collected.extend(fetch_outgoing(db, contact=contact, limit=args.limit))

    stats = summarise(collected)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps({"stats": stats, "messages": collected[:2000]}, indent=2)
    )

    print(f"Scraped {stats.get('count', 0)} outgoing messages -> {out_path}")
    for key, value in stats.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
