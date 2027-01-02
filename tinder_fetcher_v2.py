#!/usr/bin/env python3
"""
Tinder API Fetcher v2 - With full headers and pagination for likes
"""

import json
import random
import requests
import time
from datetime import datetime
from pathlib import Path

# Your auth token from mitmproxy
CREDS = json.loads(Path("tinder_creds.json").read_text())
AUTH_TOKEN = CREDS["tinder_token"]

# Tinder API base URL
BASE_URL = "https://api.gotinder.com"

# Full headers to mimic real app
HEADERS = {
    "X-Auth-Token": AUTH_TOKEN,
    "Content-Type": "application/json",
    "User-Agent": "Tinder/17.35.1 (iPhone; iOS 26.6.2; Scale/3.00)",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "platform": "ios",
    "tinder-version": "17.35.1",
    "app-version": "7981",
    "os-version": "260000600002",
    "x-supported-image-formats": "webp, jpeg",
    "persistent-device-id": "d7b8a4415ccc4737afa6c1dd2f8fbf35",
    "x-hubble-entity-id": "4d8cffe8-b0bc-4e19-8bc3-60f2130a5305",
    "x-device-ram": "7",
}

# The web client's header set, taken from DevTools "Copy as cURL" on tinder.com.
# The per-user profile endpoint rejects the iOS set above with a 401 but answers
# these. Session values live in tinder_creds.json next to the token.
WEB_SESSION_HEADERS = {
    "persistent-device-id": "persistent_device_id",
    "app-session-id": "app_session_id",
    "user-session-id": "user_session_id",
    "x-client-session": "x_client_session",
}

def _session_elapsed_seconds() -> str:
    """Integer seconds since the captured session was minted (app sends this)."""
    captured = CREDS.get("captured")
    if not captured:
        return "0"
    try:
        minted = datetime.fromisoformat(captured)
    except ValueError:
        return "0"
    delta = datetime.now() - minted
    return str(max(0, int(delta.total_seconds())))


WEB_HEADERS = {
    "x-auth-token": AUTH_TOKEN,
    "accept": "application/json",
    "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36",
    "platform": "web",
    "tinder-version": "7.45.0",
    "app-version": "1074500",
    "origin": "https://tinder.com",
    "referer": "https://tinder.com/",
    "app-session-time-elapsed": _session_elapsed_seconds(),
    "user-session-time-elapsed": _session_elapsed_seconds(),
    **{header: CREDS[key] for header, key in WEB_SESSION_HEADERS.items() if key in CREDS},
}

# Statuses that mean Tinder is refusing this token, not just this one profile.
ENRICH_ABORT_STATUSES = (401, 429)

# Seconds between profile fetches: irregular and slow, like a person browsing.
ENRICH_PAUSE_RANGE = (3.0, 6.0)


def fetch_endpoint(endpoint: str, method: str = "GET", data: dict = None, headers: dict = None) -> dict:
    """Fetch data from a Tinder API endpoint (web headers unless told otherwise).

    The captured creds are a **web** session (platform: web + session ids), so
    the iOS header set (HEADERS) is rejected 401 by the API. Default to the web
    set to match the token we hold; pass headers= explicitly to override.
    """
    url = f"{BASE_URL}{endpoint}"
    headers = headers or WEB_HEADERS
    print(f"  {method} {endpoint}")
    
    try:
        if method == "GET":
            response = requests.get(url, headers=headers, timeout=30)
        else:
            response = requests.post(url, headers=headers, json=data, timeout=30)
        
        if response.status_code == 200 or response.status_code == 201:
            return response.json()
        else:
            print(f"    Error {response.status_code}: {response.text[:200]}")
            return {"error": response.status_code, "message": response.text}
    except Exception as e:
        print(f"    Exception: {e}")
        return {"error": str(e)}


def fetch_fast_match_teasers():
    """Fetch who liked you (teasers/preview) - requires Gold."""
    return fetch_endpoint("/v2/fast-match/teasers")


def fetch_fast_match_count():
    """Fetch count of likes."""
    return fetch_endpoint("/v2/fast-match/count")


def fetch_fast_match_preview():
    """Fetch preview of likes."""
    return fetch_endpoint("/v2/fast-match/preview")


def fetch_likes_you(page_token: str = None):
    """Fetch who liked you with pagination."""
    endpoint = "/v2/fast-match?locale=en"
    if page_token:
        # Server returns `next_page_token`; feed it straight back.
        endpoint += f"&next_page_token={page_token}"
    return fetch_endpoint(endpoint)


def fetch_recommendations():
    """Fetch recommended profiles (discovery feed)."""
    return fetch_endpoint("/v2/recs/core")


def fetch_user_profile(user_id: str):
    """
    Fetch full profile data for a specific user.
    This gets the complete data including height, job, school, etc.
    Sent as the web client: the iOS header set gets a 401 here.
    """
    return fetch_endpoint(f"/user/{user_id}?locale=en", headers=WEB_HEADERS)


def fetch_matches(page_token: str = None):
    """Fetch your matches with pagination."""
    endpoint = "/v2/matches?count=60"
    if page_token:
        endpoint += f"&page_token={page_token}"
    return fetch_endpoint(endpoint)


def fetch_profile():
    """Fetch your own profile."""
    return fetch_endpoint("/v2/profile?include=likes,super_likes,gold")


def fetch_all_likes(max_pages: int = 100):
    """
    Fetch all likes with pagination.
    Rate limited to avoid detection.
    """
    all_likes = []
    page_token = None
    page = 0
    
    print("\nFetching likes (this may take a while)...")
    
    while page < max_pages:
        page += 1
        print(f"\n  Page {page}:")
        
        result = fetch_likes_you(page_token)
        
        if "error" in result:
            print(f"    Error fetching likes: {result}")
            break
        
        # Extract profiles from result
        data = result.get("data", {})
        results = data.get("results", [])
        
        if not results:
            print("    No more results")
            break
        
        all_likes.extend(results)
        print(f"    Got {len(results)} profiles (total: {len(all_likes)})")
        
        # Check for next page - use next_page_token!
        page_token = data.get("next_page_token")
        if not page_token:
            print("    No more pages")
            break
        
        # Rate limit - wait between requests to avoid detection
        time.sleep(2.0)
    
    return all_likes


def enrich_matches(matches: list) -> int:
    """
    Merge each match's full profile into its `person`, in place.

    /v2/matches only returns a stub (name, bio, photos, birth date), so job,
    school, city, height and distance have to come from the per-user endpoint.
    Already-enriched matches are skipped, so an interrupted run can be resumed.
    Stops at the first auth or rate-limit error instead of hammering a token
    Tinder has started refusing. Returns how many matches were enriched.
    """
    enriched = 0

    for i, match in enumerate(matches):
        person = match.get("person", {})
        user_id = person.get("_id")

        if not user_id or match.get("_enriched"):
            continue

        print(f"  [{i+1}/{len(matches)}] Fetching {person.get('name', 'Unknown')}...")
        full_profile = fetch_user_profile(user_id)

        if full_profile.get("error") in ENRICH_ABORT_STATUSES:
            print("    Tinder is refusing requests, stopping enrichment")
            break

        full_results = full_profile.get("results", {})
        if full_results:
            # Update person with full data, preserving existing fields
            match["person"] = {**person, **full_results}
            match["_enriched"] = True
            enriched += 1

        # Rate limit to avoid detection
        time.sleep(random.uniform(*ENRICH_PAUSE_RANGE))

    return enriched


def fetch_all_matches(max_pages: int = 20, enrich_profiles: bool = True):
    """
    Fetch all matches with pagination.
    If enrich_profiles is True, also fetch full profile data for each match.
    """
    all_matches = []
    page_token = None
    page = 0
    
    print("\nFetching matches...")
    
    while page < max_pages:
        page += 1
        
        result = fetch_matches(page_token)
        
        if "error" in result:
            break
        
        data = result.get("data", {})
        matches = data.get("matches", [])
        
        if not matches:
            break
        
        all_matches.extend(matches)
        print(f"  Page {page}: got {len(matches)} (total: {len(all_matches)})")
        
        page_token = data.get("next_page_token")
        if not page_token:
            break
        
        time.sleep(1)
    
    # Enrich matches with full profile data
    if enrich_profiles and all_matches:
        print(f"\nEnriching {len(all_matches)} match profiles with full data...")
        enrich_matches(all_matches)
    
    return all_matches


def save_data(data: dict, filename: str):
    """Save data to a JSON file."""
    output_dir = Path("data")
    output_dir.mkdir(exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = output_dir / f"{filename}_{timestamp}.json"
    
    with open(filepath, "w") as f:
        json.dump(data, f, indent=2)
    
    print(f"\nSaved to: {filepath}")
    return filepath


def main():
    print("=" * 60)
    print(" Tinder Data Fetcher v2 (with pagination)")
    print("=" * 60)
    
    all_data = {}
    
    # 1. Your profile
    print("\n[1/5] Fetching your profile...")
    profile = fetch_profile()
    all_data["my_profile"] = profile
    
    # Check if we have Gold (needed for likes)
    has_gold = profile.get("data", {}).get("gold", {})
    print(f"  Gold status: {has_gold}")
    
    # 2. Fast match count
    print("\n[2/5] Checking likes count...")
    count = fetch_fast_match_count()
    all_data["likes_count"] = count
    print(f"  Likes count: {count}")
    
    # 3. Try fetching teasers (preview of who liked you)
    print("\n[3/5] Fetching likes teasers...")
    teasers = fetch_fast_match_teasers()
    all_data["teasers"] = teasers
    
    if "error" not in teasers:
        results = teasers.get("data", {}).get("results", [])
        print(f"  Got {len(results)} teaser profiles")
    else:
        print(f"  Teasers error (may need Gold): {teasers.get('error')}")
    
    # 4. Try fetching full likes with pagination
    print("\n[4/5] Fetching all likes (paginated)...")
    likes = fetch_all_likes(max_pages=100)  # Up to 100 pages
    all_data["likes_you"] = likes
    print(f"  Total likes fetched: {len(likes)}")
    
    # 5. Fetch matches
    print("\n[5/5] Fetching all matches...")
    matches = fetch_all_matches()
    all_data["matches"] = matches
    print(f"  Total matches: {len(matches)}")
    
    # 6. Recommendations
    print("\n[Bonus] Fetching recommendations...")
    recs = fetch_recommendations()
    all_data["recommendations"] = recs
    
    # Save everything
    print("\n" + "=" * 60)
    save_data(all_data, "tinder_full_data")
    
    # Summary
    print("\n SUMMARY")
    print("=" * 60)
    print(f"  Likes (who liked you): {len(likes)}")
    print(f"  Matches: {len(matches)}")
    recs_count = len(recs.get("data", {}).get("results", [])) if "data" in recs else 0
    print(f"  Recommendations: {recs_count}")
    print("\nDone!")


if __name__ == "__main__":
    main()
