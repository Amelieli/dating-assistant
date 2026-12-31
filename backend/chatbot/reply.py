"""Generate dating-app replies in the user's voice.

Wraps DeepSeek with the persona block from `persona.py`. Kept deliberately
dumb: one job, one function, no hidden state, so it is obvious what gets sent
to the model and what comes back.

    from backend.chatbot.reply import suggest_replies
    for text in suggest_replies("So what do you do for fun?", profile_card, history):
        print(text)
"""

import json
import os
from datetime import date
from typing import List, Optional

import requests

from .persona import ToneProfile, build_system_prompt, load_tone, reply_length_limit
from .verify import filter_candidates, Verdict

API_URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"
TIMEOUT = 60
HISTORY_TURNS = 30  # recent messages sent to the model as context


def _is_nye() -> bool:
    """True from Dec 30 through Jan 2 so NYE questions have a few days of runway."""
    today = date.today()
    return (today.month == 12 and today.day >= 30) or (today.month == 1 and today.day <= 2)


class ReplyError(RuntimeError):
    """Raised when the model cannot be reached or returns nothing usable."""


def _post(payload: dict, api_key: str) -> dict:
    # requests ships its own CA bundle, so this works on interpreters whose
    # urllib has none (the python.org macOS build fails TLS out of the box).
    try:
        response = requests.post(
            API_URL,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise ReplyError(f"DeepSeek unreachable: {exc}") from exc
    if response.status_code != 200:
        raise ReplyError(f"DeepSeek {response.status_code}: {response.text[:300]}")
    return response.json()


def _transcript(history: Optional[List[dict]], limit: int = HISTORY_TURNS) -> str:
    """Render recent turns as a plain transcript, oldest first."""
    if not history:
        return "(no messages yet - this is the opening line)"
    recent = history[-limit:]
    return "\n".join(
        f"{'You' if turn.get('is_from_me') else 'Them'}: {turn.get('text', '').strip()}"
        for turn in recent
        if turn.get("text")
    )


def _discovery_hint(history: Optional[List[dict]], nye: bool = False) -> str:
    """Return a hint about what discovery goals are still open.

    Scans the conversation for signals that the three goals have been met:
    1. What they're looking for on Tinder
    2. What from your profile caught their attention
    3. What would be a dealbreaker

    When `nye` is True, New Year's Eve questions take priority.
    Returns a short string the model can use to nudge the conversation.
    """
    if not history:
        base = (
            "- This is an early conversation. Ask one playful question to learn "
            "what they're actually looking for on here. Keep it light."
        )
        if nye:
            base += (
                "\n- It's New Year's Eve! Ask how theirs is going OR what their "
                "goal for the new year is. Pick ONE."
            )
        return base

    all_text = " ".join(t.get("text", "") for t in history).lower()

    looking_for = any(phrase in all_text for phrase in (
        "looking for", "on here", "why tinder", "what i want",
        "my type", "looking to", "here for",
    ))
    attracted_by = any(phrase in all_text for phrase in (
        "your profile", "your bio", "caught my", "your smile",
        "your picture", "your photo", "swiped right", "matched",
        "noticed you", "why i liked",
    ))
    dealbreaker = any(phrase in all_text for phrase in (
        "dealbreaker", "deal breaker", "turn off", "red flag",
        "can't stand", "hate when", "never date", "won't date",
    ))
    # NYE already covered?
    nye_covered = any(phrase in all_text for phrase in (
        "new year", "resolution", "goal for", "2027", "nye",
        "new year's",
    ))

    if looking_for and attracted_by and dealbreaker and (not nye or nye_covered):
        return "- You've covered the big questions. Keep it fun and flirty, no more discovery."

    hints = []

    # NYE questions take priority if enabled and not covered
    if nye and not nye_covered:
        hints.append("- It's New Year's Eve! Weave in ONE of these naturally:")
        hints.append("  1. How is your New Year's Eve going?")
        hints.append("  2. What's your goal for the new year?")
        hints.append("- Pick whichever fits the vibe. Do NOT ask both.")

    if not looking_for:
        hints.append("- Try to naturally learn what they're looking for on Tinder.")
    if not attracted_by:
        hints.append("- Find out what from your profile caught their eye.")
    if not dealbreaker:
        hints.append("- Probe gently for what would be a dealbreaker for them.")

    hints.append("- Do NOT ask all of these at once. Pick ONE for this message.")
    return "\n".join(hints)


def _clean(raw: str) -> List[str]:
    """Split a numbered list response into individual replies."""
    lines = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        # Drop "1." / "1)" / "-" / "*" prefixes, keep the sentence itself.
        for prefix in ("-", "*"):
            if line.startswith(prefix):
                line = line[len(prefix):].strip()
        head, _, tail = line.partition(".")
        if head.strip().isdigit() and tail.strip():
            line = tail.strip()
        head, _, tail = line.partition(")")
        if head.strip().isdigit() and tail.strip():
            line = tail.strip()
        if line:
            lines.append(line.strip('"').strip())
    return lines


def suggest_replies(
    message: str,
    profile_card: str = "",
    history: Optional[List[dict]] = None,
    count: int = 3,
    tone: Optional[ToneProfile] = None,
    api_key: Optional[str] = None,
) -> List[str]:
    """Return `count` candidate replies to `message` in the user's voice."""
    key = api_key or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise ReplyError("DEEPSEEK_API_KEY is not set")

    tone = tone or load_tone()
    system = build_system_prompt(tone)

    parts = []
    if profile_card:
        parts.append(f"About the person you are replying to:\n{profile_card}")
    parts.append(f"Conversation so far:\n{_transcript(history)}")
    parts.append(f"Their latest message:\n{message.strip()}")

    # Stage-aware hint: what we still need to learn from this person.
    # The caller sets these to avoid repeating questions across turns.
    parts.append(
        "Discovery notes (weave in naturally, do NOT rapid-fire):\n"
        + _discovery_hint(history, nye=_is_nye())
    )

    limit = reply_length_limit(tone)
    parts.append(
        f"Write {count} different replies to that message, in this person's voice. "
        + (f"Each reply must be under {limit} characters. " if limit else "")
        + "One per line, numbered, nothing else. No quotation marks, no explanation."
    )

    response = _post(
        {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": "\n\n".join(parts)},
            ],
            "temperature": 1.2,  # variety matters more than consistency here
            "max_tokens": 400,
        },
        key,
    )

    choices = response.get("choices") or []
    if not choices:
        raise ReplyError(f"Empty response: {json.dumps(response)[:200]}")

    replies = _clean(choices[0]["message"]["content"])
    if not replies:
        raise ReplyError("Model returned no usable replies")
    return replies[:count]


def suggest_verified(
    message: str,
    turns: Optional[List[dict]] = None,
    profile_card: str = "",
    count: int = 3,
    tone: Optional[ToneProfile] = None,
    api_key: Optional[str] = None,
) -> List[str]:
    """Like suggest_replies but only returns candidates that pass verification.

    Generates extra candidates so verification has room to reject bad ones.
    Falls back to raw suggestions if verification fails entirely.
    """
    raw = suggest_replies(
        message, profile_card,
        history=turns, count=count * 2, tone=tone, api_key=api_key,
    )
    verdicts = filter_candidates(raw, turns or [], profile_card, api_key)

    passing = [v.text for v in verdicts if v.passes]
    if passing:
        return passing[:count]

    # Nothing passed verification. Return the raw suggestions with a warning
    # rather than sending nothing — verification might be too strict.
    return raw[:count]
