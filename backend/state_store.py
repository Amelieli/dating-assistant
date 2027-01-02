"""
Automatic save/load of dashboard state so a backend restart keeps its profiles.

The orchestrator keeps everything in memory (see ``all_profiles``), so a restart
used to wipe the dashboard. We snapshot the three stores to JSON on every
mutation and reload them when the API process starts.

The file format is the same shape ``POST /hydrate`` accepts: a list of profile
dicts, each carrying the full field set (including the lifestyle keys and the
location parts) so a reload is lossless.
"""
import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from models.profile import AppSource, MatchStatus, Profile

logger = logging.getLogger(__name__)

STATE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "dashboard_state.json",
)

# Fields written by ``Profile.to_dict`` that cannot be read straight back: the
# location is flattened into ``location`` and the lifestyle fields are nested.
_LIFESTYLE_KEYS = ("drinks", "smokes", "drugs", "religion", "politics")


def _profile_to_record(profile: Profile) -> Dict[str, Any]:
    """Full JSON-safe record: everything ``from_record`` needs to rebuild it."""
    return {
        "app_id": profile.app_id,
        "app_source": profile.app_source.value,
        "name": profile.name,
        "age": profile.age,
        "city": profile.city,
        "state": profile.state,
        "country": profile.country,
        "latitude": profile.latitude,
        "longitude": profile.longitude,
        "distance_km": profile.distance_km,
        "bio": profile.bio,
        "interests": profile.interests,
        "occupation": profile.occupation,
        "education": profile.education,
        "drinks": profile.drinks,
        "smokes": profile.smokes,
        "drugs": profile.drugs,
        "religion": profile.religion,
        "politics": profile.politics,
        "ethnicity": profile.ethnicity,
        "height_cm": profile.height_cm,
        "photo_urls": profile.photo_urls,
        "match_status": profile.match_status.value,
        "verified": profile.verified,
        "match_percentage": profile.match_percentage,
        "lists": profile.lists,
        "last_seen": profile.last_seen.isoformat(),
        "profile_created_at": (
            profile.profile_created_at.isoformat() if profile.profile_created_at else None
        ),
    }


def _parse_dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def record_to_profile(record: Dict[str, Any]) -> Profile:
    """Rebuild a ``Profile`` from a record (also tolerates a /hydrate payload)."""
    lifestyle = record.get("lifestyle") or {}
    kwargs: Dict[str, Any] = dict(
        app_id=record.get("app_id", ""),
        app_source=AppSource(record.get("app_source", "tinder")),
        name=record.get("name", "Unknown"),
        age=record.get("age", 30),
        city=record.get("city", ""),
        state=record.get("state", ""),
        country=record.get("country", "US"),
        latitude=record.get("latitude"),
        longitude=record.get("longitude"),
        distance_km=record.get("distance_km"),
        bio=record.get("bio", ""),
        interests=record.get("interests") or [],
        occupation=record.get("occupation", ""),
        education=record.get("education", ""),
        drinks=record.get("drinks", lifestyle.get("drinks")),
        smokes=record.get("smokes", lifestyle.get("smokes")),
        drugs=record.get("drugs", lifestyle.get("drugs")),
        religion=record.get("religion", lifestyle.get("religion")),
        politics=record.get("politics", lifestyle.get("politics")),
        ethnicity=record.get("ethnicity"),
        height_cm=record.get("height_cm"),
        photo_urls=record.get("photo_urls") or [],
        match_status=MatchStatus(record.get("match_status", "incoming")),
        verified=record.get("verified", False),
        match_percentage=record.get("match_percentage"),
        lists=record.get("lists") or [],
    )
    seen = _parse_dt(record.get("last_seen"))
    if seen:
        kwargs["last_seen"] = seen
    return Profile(**kwargs)


def save_state(orchestrator) -> None:
    """Write every profile in the orchestrator to the state file (atomic-ish)."""
    records = [_profile_to_record(p) for p in orchestrator.all_profiles.values()]
    tmp = f"{STATE_PATH}.tmp"
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(records, fh)
    os.replace(tmp, STATE_PATH)


def load_state(orchestrator) -> int:
    """Load the state file into the orchestrator's stores. Returns count loaded."""
    if not os.path.exists(STATE_PATH):
        return 0
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            records = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read dashboard state %s: %s", STATE_PATH, exc)
        return 0

    loaded = 0
    for record in records:
        try:
            profile = record_to_profile(record)
        except Exception as exc:  # a single bad record must not kill startup
            logger.warning("Skipping bad profile record: %s", exc)
            continue
        key = (profile.app_id, profile.app_source)
        orchestrator.all_profiles[key] = profile
        if profile.match_status == MatchStatus.INCOMING:
            orchestrator.incoming_likes[key] = profile
        elif profile.match_status == MatchStatus.MUTUAL:
            orchestrator.your_likes[key] = profile
        loaded += 1
    logger.info("Loaded %d profiles from %s", loaded, STATE_PATH)
    return loaded
