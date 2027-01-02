#!/usr/bin/env python3
"""
Hydrate the Dating Assistant with Tinder data.
Loads JSON data and posts it to the backend API.
"""

import json
import requests
from datetime import datetime
from pathlib import Path
from typing import List, Optional


API_BASE = "http://localhost:5001"


def calculate_age(birth_date_str: str) -> int:
    """Calculate age from birth date string."""
    try:
        birth_date = datetime.fromisoformat(birth_date_str.replace("Z", "+00:00"))
        today = datetime.now(birth_date.tzinfo)
        return today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))
    except:
        return 30  # Default


# Tinder descriptor ids are stable but undocumented, and several were mapped to
# the wrong concept (de_3 is Pets, not Education; Education is de_9). Keyed by id
# so a renamed display name in the payload can't silently break the mapping.
DESCRIPTOR_IDS = {
    "height": "de_30",
    "gender": "de_31",
    "education": "de_9",
    "smoking": "de_11",
    "drinking": "de_22",
    "cannabis": "de_36",
    "zodiac": "de_1",
    "workout": "de_10",
    "family_plans": "de_33",
    "love_style": "de_35",
    "religion": "de_37",
    "relationship_type": "de_38",
}


def _descriptor_choice(descriptors: dict, name: str) -> Optional[str]:
    """First selected choice name for a descriptor, or None."""
    choices = descriptors.get(DESCRIPTOR_IDS[name], {}).get("choice_selections") or []
    return choices[0].get("name") if choices else None


def _extract_height_cm(descriptors: dict) -> Optional[int]:
    """Height arrives as a measurable selection rather than a choice."""
    measurement = descriptors.get(DESCRIPTOR_IDS["height"], {}).get("measurable_selection") or {}
    value = measurement.get("value")
    if not value:
        return None
    unit = (measurement.get("unit_of_measure") or measurement.get("unit") or "cm").lower()
    return int(value * 2.54) if unit.startswith("inch") else int(value)


def _normalise_smoking(choice: Optional[str]) -> Optional[str]:
    if not choice:
        return None
    lower = choice.lower()
    if "non" in lower or "never" in lower:
        return "no"
    return "socially" if "social" in lower else "yes"


def _normalise_drinking(choice: Optional[str]) -> Optional[str]:
    if not choice:
        return None
    lower = choice.lower()
    if "never" in lower or "not" in lower or "don't" in lower or lower == "sober":
        return "no"
    if "frequent" in lower or "often" in lower or "most nights" in lower:
        return "often"
    return "socially"


def _extract_interests(user: dict, record: dict) -> List[str]:
    """Selected interests live under the record's experiment_info for likes,
    and directly on the user for a full /user/{id} profile."""
    user_interests = (
        (record.get("experiment_info") or {}).get("user_interests")
        or user.get("user_interests")
        or {}
    )
    selected = user_interests.get("selected_interests", [])
    return [i.get("name") for i in selected if i.get("name")]


def _extract_occupation(user: dict) -> str:
    jobs = user.get("jobs") or []
    if not jobs:
        return ""
    title = (jobs[0].get("title") or {}).get("name", "")
    company = (jobs[0].get("company") or {}).get("name", "")
    return f"{title} @ {company}".strip(" @")


def _distance_km(user: dict, record: Optional[dict]) -> Optional[float]:
    """Distance is returned per-record, not on the nested user object."""
    miles = (record or {}).get("distance_mi")
    if miles is None:
        miles = user.get("distance_mi")
    return round(miles * 1.60934, 1) if miles is not None else None


def convert_tinder_user_to_profile(
    user: dict,
    match_status: str = "incoming",
    record: Optional[dict] = None,
) -> dict:
    """Convert a Tinder user object to our Profile format.

    `record` is the enclosing like/match entry; some fields (distance, interests)
    only exist at that level, so passing it lets us fill in what the user object
    alone can't provide.
    """
    
    # Extract photos
    photos = []
    for photo in user.get("photos", []):
        if "url" in photo:
            photos.append(photo["url"])
        elif "processedFiles" in photo and photo["processedFiles"]:
            photos.append(photo["processedFiles"][0].get("url", ""))
    
    # Extract job info
    jobs = user.get("jobs", [])
    occupation = ""
    if jobs:
        job = jobs[0]
        title = job.get("title", {}).get("name", "") if isinstance(job.get("title"), dict) else ""
        company = job.get("company", {}).get("name", "") if isinstance(job.get("company"), dict) else ""
        occupation = f"{title} @ {company}".strip(" @")
    
    # Extract school
    schools = user.get("schools", [])
    education = schools[0].get("name", "") if schools else ""
    
    # Extract city
    city_data = user.get("city", {})
    city = city_data.get("name", "") if isinstance(city_data, dict) else ""
    
    # Descriptors keyed by id: the payload's display names are inconsistent
    # (de_30/de_31/de_37/de_38 have no name at all), so match on ids only.
    descriptors = {d.get("id"): d for d in (user.get("selected_descriptors") or []) if d.get("id")}

    height_cm = _extract_height_cm(descriptors)
    smokes = _normalise_smoking(_descriptor_choice(descriptors, "smoking"))
    drinks = _normalise_drinking(_descriptor_choice(descriptors, "drinking"))

    # School array is usually empty in practice; descriptor de_9 is the fallback.
    if not education:
        education = _descriptor_choice(descriptors, "education") or ""
    
    # Check verification from badges
    verified = False
    for badge in user.get("badges", []):
        if badge.get("type") in ["selfie_verified", "id_verified", "photo_verified"]:
            verified = True
            break
    
    return {
        "app_id": user.get("_id", ""),
        "app_source": "tinder",
        "name": user.get("name", "Unknown"),
        "age": calculate_age(user["birth_date"]) if "birth_date" in user else 30,
        "city": city,
        "state": "",
        "country": "US",
        "bio": user.get("bio", ""),
        "interests": _extract_interests(user, record or {}),
        "occupation": occupation,
        "education": education,
        "photo_urls": photos[:6],
        "match_status": match_status,
        "verified": verified or user.get("is_verified", False),
        "distance_km": _distance_km(user, record),
        "height_cm": height_cm,
        "smokes": smokes,
        "drinks": drinks,
    }


def convert_tinder_match_to_profile(match: dict) -> dict:
    """Convert a Tinder match object to our Profile format."""
    person = match.get("person", {})
    profile = convert_tinder_user_to_profile(person, match_status="mutual", record=match)
    
    # Add last message if available
    messages = match.get("messages", [])
    if messages:
        profile["last_message"] = messages[-1].get("message", "")
    
    return profile


def load_latest_tinder_data() -> dict:
    """Load the most recent Tinder data file."""
    data_dir = Path("data")
    
    # Try full data first, then regular data
    files = sorted(data_dir.glob("tinder_full_data_*.json"), reverse=True)
    if not files:
        files = sorted(data_dir.glob("tinder_data_*.json"), reverse=True)
    
    if not files:
        raise FileNotFoundError("No Tinder data files found. Run tinder_fetcher.py first!")
    
    latest_file = files[0]
    print(f"Loading: {latest_file}")
    
    with open(latest_file, "r") as f:
        return json.load(f)


def init_orchestrator():
    """Initialize the orchestrator with default config."""
    config = {
        "min_age": 18,
        "max_age": 100,
        "max_distance_km": 100,
        "must_not_smoke": False,
        "must_not_use_drugs": False,
        "use_clip": False,  # Disable CLIP for now
        "replace": True,  # this is a fresh sync: drop stale profiles for this app
        "app": "tinder",
    }
    
    print("Initializing orchestrator...")
    response = requests.post(f"{API_BASE}/init", json=config)
    
    if response.status_code == 200:
        print("  Orchestrator initialized!")
        return True
    else:
        print(f"  Failed: {response.text}")
        return False


def hydrate_profiles(profiles: list):
    """Send profiles to the backend."""
    # Check if there's an endpoint to add profiles directly
    # If not, we need to add one to the API
    
    print(f"\nHydrating {len(profiles)} profiles...")
    
    response = requests.post(
        f"{API_BASE}/hydrate",
        json={"profiles": profiles}
    )
    
    if response.status_code == 200:
        print("  Profiles hydrated successfully!")
        return response.json()
    elif response.status_code == 404:
        print("  /hydrate endpoint not found. Adding it to the API...")
        return None
    else:
        print(f"  Failed: {response.text}")
        return None


def main():
    print("=" * 60)
    print(" HYDRATE DATING AGENT WITH TINDER DATA")
    print("=" * 60)
    
    # Load Tinder data
    data = load_latest_tinder_data()
    
    # Convert recommendations
    recs = data.get("recommendations", {}).get("data", {}).get("results", [])
    rec_profiles = []
    for rec in recs:
        if "user" in rec:
            profile = convert_tinder_user_to_profile(rec["user"], match_status="incoming", record=rec)
            rec_profiles.append(profile)
    
    print(f"\nConverted {len(rec_profiles)} recommendations")
    
    # Convert likes_you (people who liked you)
    likes_you = data.get("likes_you", [])
    likes_profiles = []
    for like in likes_you:
        if "user" in like:
            profile = convert_tinder_user_to_profile(like["user"], match_status="incoming", record=like)
            likes_profiles.append(profile)
    
    print(f"Converted {len(likes_profiles)} likes (who liked you)")
    
    # Convert matches (handle both data structures)
    matches_raw = data.get("matches", [])
    if isinstance(matches_raw, dict):
        matches = matches_raw.get("data", {}).get("matches", [])
    else:
        matches = matches_raw  # Already a list
    match_profiles = []
    for match in matches:
        if "person" in match:
            profile = convert_tinder_match_to_profile(match)
            match_profiles.append(profile)
    
    print(f"Converted {len(match_profiles)} matches")
    
    # All profiles
    all_profiles = rec_profiles + match_profiles + likes_profiles
    print(f"\nTotal profiles to hydrate: {len(all_profiles)}")
    
    # Initialize orchestrator
    if not init_orchestrator():
        print("Failed to initialize. Is the backend running?")
        return
    
    # Try to hydrate
    result = hydrate_profiles(all_profiles)
    
    if result is None:
        print("\nThe /hydrate endpoint doesn't exist yet.")
        print("Let me add it to the API...")
        
        # Save profiles to a temp file so the API can load them
        temp_file = Path("data/profiles_to_hydrate.json")
        with open(temp_file, "w") as f:
            json.dump(all_profiles, f, indent=2)
        print(f"Saved profiles to: {temp_file}")
        print("\nNeed to add /hydrate endpoint to backend/api.py")
    
    print("\n" + "=" * 60)
    print(" SUMMARY")
    print("=" * 60)
    print(f"  Recommendations: {len(rec_profiles)}")
    print(f"  Matches: {len(match_profiles)}")
    print(f"  Total: {len(all_profiles)}")


if __name__ == "__main__":
    main()
