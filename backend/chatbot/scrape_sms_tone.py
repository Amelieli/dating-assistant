#!/usr/bin/env python3
"""Scrape the user's own outgoing texts into a tone profile for the chatbot.

Reads a *copy* of `~/Library/Messages/chat.db` (opening the live file directly
can lock it out from under Messages) and writes `data/sms_tone.json`.

Only messages the user sent are read. Incoming messages never enter the tone
file, because the goal is to learn how the user talks, not how they are talked
to.

Usage:
    python -m backend.chatbot.scrape_sms_tone
    python -m backend.chatbot.scrape_sms_tone --include '+15089819593' --limit 500
"""

import argparse
import json
import re
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

DEFAULT_DB = Path.home() / "Library" / "Messages" / "chat.db"
DEFAULT_OUT = Path("data/sms_tone.json")

MIN_EXAMPLE_LEN = 18
MAX_EXAMPLE_LEN = 160

# Words that carry no personality signal - they are just how English works.
STOPWORDS = {
    "the", "and", "for", "you", "your", "are", "was", "were", "have", "has", "had",
    "that", "this", "with", "not", "but", "from", "can", "how", "what", "when",
    "who", "why", "too", "just", "out", "about", "they", "them", "there", "here",
    "did", "does", "don", "get", "got", "his", "her", "our", "its", "will", "would",
    "should", "could", "all", "any", "been", "being", "than", "then", "into", "over",
}

# Objects and components, not emoji: the U+FFFC attachment placeholder and the
# variation selector show up thousands of times and would read as "favourites".
NON_EMOJI = {"\ufffc", "\ufe0f", "\u200d", "\ufe0e"}


def is_real_emoji(char: str) -> bool:
    """True for actual picture emoji, excluding placeholders and punctuation."""
    if char in NON_EMOJI or not char.isprintable() or char.isascii():
        return False
    # CJK ideographs, full-width forms (，！) and general punctuation are text.
    return not (
        "\u4e00" <= char <= "\u9fff"
        or "\u3000" <= char <= "\u303f"
        or "\uff00" <= char <= "\uffef"
        or "\u2000" <= char <= "\u206f"
    )


def _copy_db(source: Path) -> Path:
    """Snapshot the Messages DB into a temp file so the live one is untouched."""
    if not source.exists():
        raise FileNotFoundError(f"Messages database not found: {source}")
    handle = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    handle.write(source.read_bytes())
    handle.close()
    return Path(handle.name)


def fetch_sent_texts(db: Path, limit: int, include: Optional[List[str]] = None) -> List[str]:
    """Outgoing message bodies, newest first."""
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        sql = (
            "SELECT m.text FROM message m "
            "JOIN handle h ON h.ROWID = m.handle_id "
            "WHERE m.is_from_me = 1 AND m.text IS NOT NULL AND length(trim(m.text)) > 0"
        )
        params: list = []
        if include:
            placeholders = ",".join("?" * len(include))
            sql += f" AND h.id IN ({placeholders})"
            params.extend(include)
        sql += " ORDER BY m.date DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return [row[0].strip() for row in rows if row[0] and row[0].strip()]


def compute_stats(texts: List[str]) -> Dict:
    """Measured habits, not guesses. Every key is a percentage or a length."""
    n = len(texts)
    if not n:
        return {"count": 0}

    lengths = sorted(len(t) for t in texts)

    def pct(predicate) -> float:
        return round(100 * sum(1 for t in texts if predicate(t)) / n, 1)

    emoji = Counter(c for t in texts for c in t if ord(c) > 0x2100)
    words = Counter(w.lower() for t in texts for w in re.findall(r"[A-Za-z']+", t) if len(w) > 2)

    return {
        "count": n,
        "avg_length": round(sum(lengths) / n, 1),
        # Median beats mean for style: a few long messages drag the average up
        # and would tell the model to write paragraphs it never writes.
        "median_length": lengths[n // 2],
        "uses_emoji_pct": pct(lambda t: any(ord(c) > 0x2100 for c in t)),
        "uses_lowercase_start_pct": pct(lambda t: t[:1].islower()),
        "uses_exclamation_pct": pct(lambda t: "!" in t),
        "asks_question_pct": pct(lambda t: "?" in t),
        "says_lol_pct": pct(lambda t: "lol" in t.lower() or "haha" in t.lower()),
        "no_terminal_punct_pct": pct(lambda t: not t.rstrip().endswith((".", "!", "?"))),
        "short_pct": pct(lambda t: len(t) <= 20),
        "top_emoji": [e for e, _ in emoji.most_common(40) if is_real_emoji(e)][:10],
        # Skip function words: "the, and, you" say nothing about personality.
        "top_words": [w for w, _ in words.most_common(80) if w not in STOPWORDS][:12],
    }


def pick_examples(texts: List[str], limit: int = 40) -> List[Dict]:
    """Deduplicated few-shot anchors of a teachable length."""
    seen, examples = set(), []
    for text in texts:
        key = text.lower()
        if key in seen or not (MIN_EXAMPLE_LEN <= len(text) <= MAX_EXAMPLE_LEN):
            continue
        seen.add(key)
        examples.append({"text": text, "length": len(text)})
        if len(examples) >= limit:
            break
    return examples


def build_profile(texts: List[str]) -> Dict:
    return {"stats": compute_stats(texts), "messages": pick_examples(texts)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--limit", type=int, default=3000)
    parser.add_argument(
        "--include", action="append",
        help="Only these handles (repeatable). Default: every 1:1 thread.",
    )
    args = parser.parse_args()

    db = _copy_db(args.db)
    try:
        texts = fetch_sent_texts(db, args.limit, args.include)
    finally:
        db.unlink(missing_ok=True)

    if not texts:
        print("No outgoing messages found - check Full Disk Access for your terminal.")
        return 1

    profile = build_profile(texts)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(profile, indent=2, ensure_ascii=False))

    stats = profile["stats"]
    print(f"Scraped {stats['count']} sent messages -> {args.out}")
    print(f"  median length: {stats['median_length']} chars")
    print(f"  emoji used in: {stats['uses_emoji_pct']}% of messages")
    print(f"  no end punctuation: {stats['no_terminal_punct_pct']}%")
    print(f"  few-shot anchors: {len(profile['messages'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
