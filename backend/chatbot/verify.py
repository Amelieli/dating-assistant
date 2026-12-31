"""Verify that a candidate reply makes sense in context before sending.

The pipeline is:  generate → verify → filter → pick

Verification is a second, cheaper DeepSeek call that grades a reply on four
axes and returns a verdict. It is intentionally separate from generation so
the checks can't be optimised away by the same prompt that produced the text.
"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

import requests

from .persona import ToneProfile, load_tone

API_URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"
TIMEOUT = 30  # verification is cheaper than generation, keep it tight

# ---------------------------------------------------------------------------
# Score & verdict
# ---------------------------------------------------------------------------


class Verdict:
    """One verified reply with its rationale."""

    __slots__ = ("text", "passes", "score", "topic_match", "acknowledges",
                 "contradiction", "hallucination", "diagnosis")

    def __init__(
        self,
        text: str,
        passes: bool,
        score: int,
        topic_match: bool,
        acknowledges: bool,
        contradiction: bool,
        hallucination: bool,
        diagnosis: str = "",
    ):
        self.text = text
        self.passes = passes
        self.score = score
        self.topic_match = topic_match
        self.acknowledges = acknowledges
        self.contradiction = contradiction
        self.hallucination = hallucination
        self.diagnosis = diagnosis

    def __repr__(self) -> str:
        return (
            f"Verdict(passes={self.passes}, score={self.score}, "
            f"topic={self.topic_match}, ack={self.acknowledges}, "
            f"contra={self.contradiction}, hallu={self.hallucination})"
        )


# ---------------------------------------------------------------------------
# The check itself
# ---------------------------------------------------------------------------

VERIFY_PROMPT = """You are a strict dating-app QA checker. Grade this candidate reply.

Context:
- The user (YOU) is responding to THEM.
- Profile card: facts about THEM that can be referenced.
- Conversation: the recent exchange, oldest first.
- Candidate reply: what the user is about to send.

Answer as JSON only (no markdown, no explanation outside the JSON):

{
  "topic_match": true/false,
  "acknowledges_last_message": true/false,
  "contradicts_earlier": true/false,
  "hallucinates": true/false,
  "diagnosis": "one short sentence explaining the verdict"
}

Rules:
- topic_match: the reply is about the same subject they just brought up, or naturally pivots from it. False if it's a total non-sequitur.
- acknowledges_last_message: the reply shows awareness of what they just said. It doesn't need to answer a question directly, but it can't ignore an obvious one.
- contradicts_earlier: the reply says something that conflicts with an earlier message from the same speaker.
- hallucinates: the reply references a fact about THEM that is NOT in the profile card and NOT in the conversation (e.g. "how was Hawaii?" when Hawaii was never mentioned).
"""


def _post(payload: dict, api_key: str) -> dict:
    try:
        response = requests.post(
            API_URL,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"DeepSeek unreachable during verification: {exc}") from exc
    if response.status_code != 200:
        raise RuntimeError(f"DeepSeek {response.status_code}: {response.text[:300]}")
    return response.json()


def _transcript(turns: List[dict], limit: int = 12) -> str:
    """Last N turns, oldest first, with clear speaker labels."""
    if not turns:
        return "(empty)"
    recent = turns[-limit:]
    return "\n".join(
        f"{'YOU' if t.get('is_from_me') else 'THEM'}: {t.get('text', '').strip()}"
        for t in recent
        if t.get("text")
    )


def _parse(raw: str) -> Optional[dict]:
    """Extract the first JSON object from model output (may be wrapped)."""
    # Find the outermost braces
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(raw[start:end + 1])
    except json.JSONDecodeError:
        return None


def verify(
    candidate: str,
    turns: List[dict],
    profile_card: str = "",
    api_key: Optional[str] = None,
) -> Verdict:
    """Check one candidate reply for contextual sanity.

    Returns a Verdict; ``verdict.passes`` is True when all four checks
    are green. A failing verdict should block the send.
    """
    key = api_key or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")

    parts = []
    if profile_card:
        parts.append(f"Profile card (facts about THEM):\n{profile_card}")
    parts.append(f"Conversation:\n{_transcript(turns)}")
    parts.append(f"Candidate reply (what YOU are about to send):\n{candidate}")

    response = _post(
        {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": VERIFY_PROMPT},
                {"role": "user", "content": "\n\n".join(parts)},
            ],
            "temperature": 0.0,  # verification must be deterministic
            "max_tokens": 200,
        },
        key,
    )

    choices = response.get("choices") or []
    if not choices:
        raise RuntimeError("Empty verification response")

    raw = choices[0]["message"]["content"]
    parsed = _parse(raw)

    if parsed is None:
        # If the model won't return valid JSON, err on the side of caution
        return Verdict(candidate, False, 0, False, False, False, False,
                       diagnosis="verification model returned unparseable output")

    score = sum([
        1 if parsed.get("topic_match") else 0,
        1 if parsed.get("acknowledges_last_message") else 0,
        1 if not parsed.get("contradicts_earlier") else 0,
        1 if not parsed.get("hallucinates") else 0,
    ])

    return Verdict(
        text=candidate,
        passes=all([
            parsed.get("topic_match"),
            parsed.get("acknowledges_last_message"),
            not parsed.get("contradicts_earlier"),
            not parsed.get("hallucinates"),
        ]),
        score=score,
        topic_match=parsed.get("topic_match", False),
        acknowledges=parsed.get("acknowledges_last_message", False),
        contradiction=parsed.get("contradicts_earlier", False),
        hallucination=parsed.get("hallucinates", False),
        diagnosis=parsed.get("diagnosis", "")[:200],
    )


def filter_candidates(
    replies: List[str],
    turns: List[dict],
    profile_card: str = "",
    api_key: Optional[str] = None,
) -> List[Verdict]:
    """Verify every reply and return them sorted best-first.

    Replies that fail verification are included but marked ``passes=False``
    so the caller can decide whether to skip them or show a warning.
    """
    results = []
    for text in replies:
        try:
            v = verify(text, turns, profile_card, api_key)
            results.append(v)
        except Exception:
            # If verification itself fails, don't block — flag it
            results.append(Verdict(
                text, False, -1, False, False, False, False,
                diagnosis="verification call failed",
            ))
    results.sort(key=lambda v: (v.passes, v.score), reverse=True)
    return results
