"""Send messages on Tinder, in the user's voice.

Three layers, each independently testable:

    fetch_matches()    - read matches and their message history
    build_history()    - turn a match into the transcript `reply.py` expects
    send_message()     - POST one message to one match

`suggest()` glues them for the interactive flow. Nothing here sends on its own:
the CLI always confirms before a message leaves the machine.
"""

import json
import re
from datetime import datetime
from typing import Dict, List, Optional

import tinder_fetcher_v2 as fetch
from hydrate_app import convert_tinder_user_to_profile
from swipe_config import age_from_birthdate

from .persona import build_persona_card
from .reply import suggest_replies, suggest_verified


def clean_bio(bio: Optional[str]) -> str:
    """Strip Tinder's markup so the prompt gets plain prose."""
    if not bio:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", bio)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"[ \t]+", " ", text).strip()


_OWN_ID: Optional[str] = None


def my_user_id(user_id: Optional[str] = None) -> str:
    """The user's own Tinder id, used to attribute each message.

    `/profile` returns the object at the top level rather than under `data`,
    unlike every other endpoint here, so it needs its own unwrapping. Cached,
    because the match list attributes one message per row and this is a live
    HTTP call.
    """
    global _OWN_ID
    if user_id:
        return user_id
    if _OWN_ID:
        return _OWN_ID
    response = fetch.fetch_endpoint("/profile")
    if "error" in response:
        raise RuntimeError(f"Could not load own profile: {response['error']}")
    profile = response.get("data") or response
    own_id = profile.get("_id")
    if not own_id:
        raise RuntimeError("Could not determine your own Tinder id")
    _OWN_ID = own_id
    return own_id


_MAX_PAGE = 100  # server rejects count > 100 with 400


def fetch_match(match_id: str) -> Optional[Dict]:
    """One match by id, or None if Tinder has no such match.

    This is the source of truth for "did we match". The bulk /v2/matches list
    only returns the first 100, so searching it misses real matches.
    """
    response = fetch.fetch_endpoint(f"/v2/matches/{match_id}")
    if response.get("error") == 404:
        return None
    if "error" in response:
        raise RuntimeError(f"Could not load match: {response['error']}")
    return response.get("data") or None


def fetch_matches(count: int = 30, max_pages: int = 10) -> List[Dict]:
    """Recent matches, newest activity first.

    The server caps a single page at 100 and pages with `next_page_token`, so
    anything past the first page needs following the token. We stop once we
    have `count` matches or the token runs out.
    """
    matches: List[Dict] = []
    token = None
    for _ in range(max_pages):
        page_size = min(_MAX_PAGE, max(count - len(matches), 1))
        url = f"/v2/matches?count={page_size}"
        if token:
            url += f"&next_page_token={token}"
        response = fetch.fetch_endpoint(url)
        if "error" in response:
            raise RuntimeError(f"Could not load matches: {response['error']}")
        data = response.get("data") or {}
        matches.extend(data.get("matches") or [])
        token = data.get("next_page_token")
        if not token or len(matches) >= count:
            break
    return matches


def is_from_me(raw: Dict, my_id: str) -> bool:
    """True when the message was sent by the user rather than the match.

    Tinder marks the sender with an id in `from`, not a boolean. Comparing
    against the *other party's* id (the old approach) inverts every
    conversation, so the user's own id is the only safe reference.
    """
    sender = raw.get("from") or ""
    if not sender or not my_id:
        return False
    return my_id == sender or my_id.startswith(sender) or sender.startswith(my_id)


def fetch_thread(match_id: str, count: int = 100) -> List[Dict]:
    """Full message history for one match, newest first.

    `/v2/matches` only embeds the single latest message, so any real
    conversation has to come from this endpoint.
    """
    response = fetch.fetch_endpoint(f"/v2/matches/{match_id}/messages?count={count}")
    if "error" in response:
        raise RuntimeError(f"Could not load thread {match_id}: {response['error']}")
    return (response.get("data") or {}).get("messages") or []


def build_history(match: Dict, my_id: Optional[str] = None) -> List[Dict]:
    """Tinder messages -> the {is_from_me, text} shape reply.py wants.

    Tinder returns messages newest-first and marks the sender with an id rather
    than a flag; both quirks are normalised here and nowhere else. The thread
    is fetched once and cached on the match.
    """
    own_id = my_user_id(my_id)
    if "_thread" not in match:
        match["_thread"] = fetch_thread(match["id"])
    turns = []
    for raw in reversed(match["_thread"]):
        text = (raw.get("message") or "").strip()
        if text:
            turns.append({"is_from_me": is_from_me(raw, own_id), "text": text})
    return turns


def latest_incoming(turns: List[Dict]) -> str:
    """The most recent message that was not sent by the user."""
    for turn in reversed(turns):
        if not turn["is_from_me"]:
            return turn["text"]
    return ""


def awaits_reply(turns: List[Dict]) -> bool:
    """True when it is the user's turn: nobody has spoken yet, or they spoke last.

    Answering after the user already replied would respond to a message that
    has been dealt with - a double text.
    """
    return not turns or not turns[-1]["is_from_me"]


def send_message(match_id: str, text: str) -> Dict:
    """POST one message to one match. Returns the API response."""
    response = fetch.fetch_endpoint(f"/user/matches/{match_id}", method="POST", data={"message": text})
    if "error" in response:
        raise RuntimeError(f"Send failed for {match_id}: {response['error']}")
    return response


def format_match(match: Dict) -> str:
    """One-line summary for the picker.

    Built from the latest message `/v2/matches` already embeds, so listing
    matches never costs a thread request per row.
    """
    person = match.get("person") or {}
    activity = (match.get("last_activity_date") or "")[:16].replace("T", " ")
    latest = (match.get("messages") or [{}])[-1]
    text = (latest.get("message") or "").strip()
    speaker = "You" if is_from_me(latest, my_user_id()) else "Them"
    preview = f"{speaker}: {text[:40]}" if text else "(no message)"
    return f"{person.get('name', '?')[:14]:14.14} {activity:16}  {preview}"


def full_person(match: Dict) -> Dict:
    """The match's person with their full profile merged in, fetched once.

    `/v2/matches` only carries a stub (name, bio, birth date). If the profile
    fetch is refused the stub comes back as is and the card just says less.
    """
    if not match.get("_enriched"):
        fetch.enrich_matches([match])
    return match.get("person") or {}


def profile_card(match: Dict) -> str:
    """Persona card for a match, built from their full Tinder profile.

    The shared converter turns Tinder's fields (jobs, schools, city,
    descriptors, interests) into profile fields; what is left is renaming them
    to the snapshot shape the card builder reads. Age stays None when Tinder
    hides it, so the card never states an invented one.
    """
    person = full_person(match)
    profile = convert_tinder_user_to_profile(person, record=match)
    snapshot = {
        **profile,
        "age": age_from_birthdate(person.get("birth_date")),
        "bio": clean_bio(profile["bio"]),
        "location": profile["city"],
        "lifestyle": {"smokes": profile["smokes"], "drinks": profile["drinks"]},
    }
    return build_persona_card(snapshot)


def suggest(match: Dict, count: int = 3) -> List[str]:
    """Candidate replies for a match, grounded in their profile and history.

    Uses the verified path so bad candidates are filtered before they reach
    a human (or an auto-send script).
    """
    turns = build_history(match)
    opening = latest_incoming(turns)
    if not opening:
        opening = (match.get("person") or {}).get("name") or ""
    return suggest_verified(opening, turns, profile_card(match), count=count)
