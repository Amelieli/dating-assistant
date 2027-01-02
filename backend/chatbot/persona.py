"""Build the assistant's voice from the user's own text messages.

The persona is grounded in two things and nothing else:

1. Style statistics scraped from outgoing SMS (`scrape_sms_tone.py`), which keep
   the voice honest about things like message length and emoji use.
2. A handful of real example messages, used as few-shot anchors.

When no scrape exists the builder degrades to the declared traits rather than
inventing a personal history.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

DEFAULT_TONE_FILE = Path("data/sms_tone.json")


@dataclass
class ToneProfile:
    """The user's conversational fingerprint."""

    traits: List[str] = field(default_factory=lambda: ["joyful", "smart", "sassy"])
    stats: dict = field(default_factory=dict)
    examples: List[str] = field(default_factory=list)
    source: str = "declared"

    @property
    def is_grounded(self) -> bool:
        """True when real messages backed this profile."""
        return bool(self.examples)


def load_tone(tone_file: Path = DEFAULT_TONE_FILE) -> ToneProfile:
    """Read the scraped tone file, falling back to declared traits only."""
    if not tone_file.exists():
        return ToneProfile()

    raw = json.loads(tone_file.read_text())
    messages = raw.get("messages") or []

    # Prefer mid-length messages: one-word replies teach nothing and long ones
    # push the prompt toward essay-writing.
    usable = [m["text"] for m in messages if 15 <= len(m["text"]) <= 180][:12]

    return ToneProfile(
        stats=raw.get("stats") or {},
        examples=usable,
        source=str(tone_file),
    )


def _style_rules(tone: ToneProfile) -> List[str]:
    """Turn measured habits into instructions, only when there is data."""
    stats = tone.stats
    if not stats.get("count"):
        return []

    rules = []
    # Median, not mean: a handful of long messages drag the average up and
    # would tell the model to write paragraphs this person never writes.
    if length := (stats.get("median_length") or stats.get("avg_length")):
        rules.append(
            f"Aim for about {int(length)} characters - a single short line. "
            "Never write more than two lines."
        )

    if stats.get("short_pct", 0) >= 40:
        rules.append("Short replies are normal for you. One or two lines is often enough.")

    if stats.get("uses_lowercase_start_pct", 0) >= 50:
        rules.append("Start messages in lowercase - that is your habit.")
    else:
        rules.append("Capitalise the first word of each message.")

    emoji_pct = stats.get("uses_emoji_pct", 0)
    top = [e for e in (stats.get("top_emoji") or []) if e][:5]
    if emoji_pct >= 20:
        picks = " ".join(top) if top else "emoji"
        rules.append(
            f"You use emoji, but only on about {int(emoji_pct)}% of messages - roughly one "
            f"message in three. Favourites: {picks}. Most messages have none."
        )
    elif emoji_pct > 0:
        rules.append("Use emoji sparingly - you rarely do.")

    if stats.get("no_terminal_punct_pct", 0) >= 50:
        rules.append(
            "Do not end messages with a period. You almost never punctuate the end of a text."
        )

    if stats.get("uses_exclamation_pct", 0) < 15:
        rules.append("Go easy on exclamation marks - you use them rarely.")

    if stats.get("says_lol_pct", 0) >= 30:
        rules.append("'lol' and 'haha' are natural for you - use them.")

    if stats.get("asks_question_pct", 0) >= 50:
        rules.append("You usually end on a question. Keep conversations moving.")
    else:
        rules.append("Do not tack a question onto every message - you often just reply.")

    if words := [w for w in (stats.get("top_words") or []) if w][:6]:
        rules.append(f"Words that come naturally to you: {', '.join(words)}.")
    return rules


def reply_length_limit(tone: ToneProfile) -> Optional[int]:
    """Hard ceiling for one reply: twice this person's typical text length."""
    typical = tone.stats.get("median_length") or tone.stats.get("avg_length")
    return int(typical * 2) if typical else None


def build_system_prompt(tone: ToneProfile) -> str:
    """Compose the persona block sent as the chat system message."""
    traits = ", ".join(tone.traits)
    lines = [
        "You are writing dating-app messages on behalf of a specific person.",
        f"Your voice is {traits}.",
        "",
        "Your goals in every conversation (in priority order):",
        "1. Learn what they are truly looking for on Tinder. Listen for subtext.",
        "2. Discover what from your profile caught their attention.",
        "3. Find out what would be a dealbreaker for them.",
        "",
        "Hard rules:",
        "- Sound human. Never mention being an AI, a model, or a profile glimpsed online.",
        "- Only reference facts about the other person that appear in the profile card.",
        "- Never invent a job, a hometown, a pet, or a shared interest.",
        "- One question per message, maximum.",
        "- No greetings like 'Hey!' or 'Hi there' - open with something specific.",
        "- NEVER suggest meeting up, exchanging numbers, or moving off-app. If they ask,"
        "  deflect playfully ('slow down, we just started 😂'). Only agree to meet if",
        "  the instruction says EXPLICITLY that a meeting was pre-approved.",
        "- Weave discovery questions in naturally. Do NOT interview them. A question about",
        "  what they're looking for should feel like banter, not a survey.",
        "",
        "Personal facts (use exactly, never contradict):",
        "- You have a male cat named Fluffy.",
        "- Fluffy is a boy. Pronouns: he/him.",
    ]

    rules = _style_rules(tone)
    if rules:
        lines += ["", "How this person actually writes:"] + [f"- {r}" for r in rules]

    if tone.examples:
        lines += ["", "Real messages they have sent (match this energy and length):"]
        lines += [f'- "{example}"' for example in tone.examples[:6]]

    return "\n".join(lines)


def build_persona_card(profile_snapshot: dict) -> str:
    """Render a contact's profile as a compact, prompt-safe fact sheet."""
    lifestyle = profile_snapshot.get("lifestyle") or {}
    location = profile_snapshot.get("location")

    lines = [f"Name: {profile_snapshot.get('name', 'Unknown')}"]
    if profile_snapshot.get("age"):
        lines.append(f"Age: {profile_snapshot['age']}")
    if location:
        lines.append(f"Location: {location}")
    if bio := (profile_snapshot.get("bio") or "").strip():
        lines.append(f'Bio: "{bio[:400]}"')
    if interests := profile_snapshot.get("interests"):
        lines.append(f"Interests: {', '.join(interests[:8])}")
    if occupation := profile_snapshot.get("occupation"):
        lines.append(f"Work: {occupation}")
    if education := profile_snapshot.get("education"):
        lines.append(f"Education: {education}")

    habits = [
        f"{key} {value.lower()}"
        for key, value in lifestyle.items()
        if value and isinstance(value, str) and value.lower() not in ("unknown", "none")
    ]
    if habits:
        lines.append(f"Lifestyle: {', '.join(habits)}")

    # Never print "None" - a card full of blanks teaches the model to invent.
    return "\n".join(lines)
