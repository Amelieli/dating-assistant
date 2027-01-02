"""Reconcile the dashboard with the live Tinder account, slowly.

Two phases, both resumable through data/sync_staging.json:

  1. verify_matches - for every profile we label MATCH (plus everyone in the
     24 Dec matches pull), ask Tinder for that match by id. 200 means a real
     match; 404 means it is gone, so the label is wrong.
  2. fetch_likes    - walk the likes-you list (fast-match, 20 per page) and
     pull the full profile for anyone we don't have yet.

Pacing is deliberately slow (a request every few seconds, longer pauses now
and then). Any 401 or 429 stops the run at once. Output goes to a staging
file; `merge` applies it to data/dashboard_state.json, which the running
server must not be writing to at the same time.

Usage:
    .venv/bin/python sync_tinder_full.py run      # resumable
    .venv/bin/python sync_tinder_full.py status
    .venv/bin/python sync_tinder_full.py distance mutual  # per-profile distance
    .venv/bin/python sync_tinder_full.py distance all     # every profile (slow)
    .venv/bin/python sync_tinder_full.py merge    # apply staging to state
"""

import json
import os
import random
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "backend"))

import tinder_fetcher_v2 as fetch  # noqa: E402
from chatbot import tinder_send as ts  # noqa: E402
from hydrate_app import convert_tinder_user_to_profile  # noqa: E402

STATE = os.path.join(ROOT, "data", "dashboard_state.json")
STAGING = os.path.join(ROOT, "data", "sync_staging.json")
MATCH_PULL = os.path.join(ROOT, "data", "tinder_full_data_20261224_144134.json")

ABORT = (401, 429)
ABORT_MAX_ERRORS = 3
PROFILE_PAUSE = (4.0, 7.0)
PAGE_PAUSE = (8.0, 14.0)
LONG_PAUSE_EVERY = 25
LONG_PAUSE = (45.0, 90.0)
TRANSIENT_RETRIES = 3
TRANSIENT_WAIT = 90.0


def _pause(rng):
    time.sleep(random.uniform(*rng))


class Pacer:
    """Counts requests so every Nth one gets a longer pause."""

    def __init__(self):
        self.count = 0

    def after_request(self, rng):
        self.count += 1
        if self.count % LONG_PAUSE_EVERY == 0:
            _pause(LONG_PAUSE)
        else:
            _pause(rng)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_staging():
    if os.path.exists(STAGING):
        with open(STAGING) as f:
            st = json.load(f)
        st.setdefault("user_distance", {})
        return st
    return {"verified": {}, "new_profiles": {}, "distance": {},
            "pages_done": 0, "next_token": None, "errors": 0,
            "started": _now(), "phase": "verify"}


def save_staging(st):
    tmp = STAGING + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STAGING)


def load_state():
    with open(STATE) as f:
        return json.load(f)


def verify_matches(st, pacer, me):
    """Phase 1: confirm each MATCH label against Tinder's own match record."""
    records = load_state()
    with open(MATCH_PULL) as f:
        pull_ids = {m["id"].split(me)[0] for m in json.load(f).get("matches", [])}
    candidates = [r for r in records
                  if r.get("match_status") == "mutual" or r["app_id"] in pull_ids]
    todo = [r for r in candidates if r["app_id"] not in st["verified"]]
    print(f"verify: {len(candidates)} candidates, {len(todo)} left")

    for record in todo:
        pid = record["app_id"]
        try:
            match = ts.fetch_match(pid + me)
        except RuntimeError as e:
            st["errors"] += 1
            print(f"  {record.get('name')}: error {e}")
            if st["errors"] >= ABORT_MAX_ERRORS:
                return False
            pacer.after_request(PROFILE_PAUSE)
            continue
        if match is None:
            st["verified"][pid] = {"name": record.get("name"), "live": False}
        else:
            last = (match.get("messages") or [{}])[-1].get("message") if match.get("messages") else None
            st["verified"][pid] = {"name": record.get("name"), "live": True,
                                   "last_message": last}
        print(f"  {record.get('name')}: {'MATCH' if st['verified'][pid]['live'] else 'gone'}")
        save_staging(st)
        pacer.after_request(PROFILE_PAUSE)
    return True


def _get_page(url):
    """GET a page, retrying network hiccups (not 401/429) after a wait."""
    page = {}
    for attempt in range(TRANSIENT_RETRIES + 1):
        page = fetch.fetch_endpoint(url)
        error = page.get("error")
        if error in ABORT or "error" not in page or isinstance(error, int):
            return page
        print(f"  network error ({attempt + 1}): {error} - waiting")
        time.sleep(TRANSIENT_WAIT)
    return page


def fetch_likes(st, pacer):
    """Phase 2: page the likes-you list and pull full profiles we don't have."""
    known = {r["app_id"] for r in load_state()}
    while True:
        url = "/v2/fast-match?locale=en"
        if st["next_token"]:
            url += f"&next_page_token={st['next_token']}"
        page = _get_page(url)
        if page.get("error") in ABORT or "error" in page:
            st["errors"] += 1
            print(f"  page error: {page.get('error')} - stopping")
            return False
        data = page.get("data") or {}
        items = data.get("results") or []

        for item in items:
            pid = (item.get("user") or {}).get("_id")
            if not pid:
                continue
            if item.get("distance_mi") is not None:
                st["distance"][pid] = round(item["distance_mi"] * 1.60934, 1)
            if pid in known or pid in st["new_profiles"]:
                continue
            # The likes-list item already carries the profile (name, bio,
            # photos, job, school, descriptors). Using it means no per-user
            # call, which Tinder answers with 403 for most of these people.
            st["new_profiles"][pid] = convert_tinder_user_to_profile(
                item["user"], match_status="incoming", record=item)
            print(f"  + {st['new_profiles'][pid].get('name')}")

        st["pages_done"] += 1
        st["next_token"] = data.get("next_page_token")
        save_staging(st)
        print(f"page {st['pages_done']}: {len(items)} items, "
              f"{len(st['new_profiles'])} new so far")
        if not st["next_token"] or not items:
            return True
        _pause(PAGE_PAUSE)


def refresh_distances(st, pacer, group):
    """Phase 3: read each profile's own distance from /user/{id}.

    The likes list only covers a few of our profiles, so this is the reliable
    source: it matches what the Tinder app shows for that person right now.
    `group` is "mutual" (matches first) or "all". Blocked (403) profiles are
    recorded as None instead of retried forever.
    """
    records = load_state()
    todo = [r for r in records
            if r["app_id"] not in st["user_distance"]
            and (group == "all" or r.get("match_status") == "mutual")]
    print(f"distance[{group}]: {len(todo)} to read")
    for record in todo:
        pid = record["app_id"]
        full = fetch.fetch_user_profile(pid)
        if full.get("error") in ABORT:
            st["errors"] += 1
            print(f"  stop - Tinder answered {full.get('error')}")
            save_staging(st)
            return False
        user = full.get("results")
        if user is None:
            st["user_distance"][pid] = {"blocked": True}
        else:
            miles = user.get("distance_mi")
            st["user_distance"][pid] = {
                "km": round(miles * 1.60934, 1) if miles is not None else None}
        save_staging(st)
        pacer.after_request(PROFILE_PAUSE)
    return True


def distance(group):
    st = load_staging()
    if refresh_distances(st, Pacer(), group):
        print(f"distance[{group}] done: {len(st['user_distance'])} read")


def run():
    me = ts.my_user_id()
    st = load_staging()
    pacer = Pacer()
    if st["phase"] == "verify":
        if not verify_matches(st, pacer, me):
            print("stopped in verify phase; rerun to resume")
            return
        st["phase"] = "likes"
        save_staging(st)
    if st["phase"] == "likes":
        if fetch_likes(st, pacer):
            st["phase"] = "done"
            save_staging(st)
    print(f"phase={st['phase']} errors={st['errors']}")


def status():
    st = load_staging()
    gone = sum(1 for v in st["verified"].values() if not v["live"])
    print(f"phase={st['phase']} verified={len(st['verified'])} "
          f"gone={gone} pages={st['pages_done']} "
          f"new={len(st['new_profiles'])} errors={st['errors']}")


def merge():
    """Apply staging to the dashboard state. Stop the server first."""
    st = load_staging()
    records = load_state()
    by_id = {r["app_id"]: r for r in records}

    for pid, v in st["verified"].items():
        record = by_id.get(pid)
        if record is None:
            continue
        if v["live"]:
            record["match_status"] = "mutual"
        else:
            record["match_status"] = "incoming"
            record["unmatched_check"] = _now()

    for pid, km in st["distance"].items():
        if pid in by_id:
            by_id[pid]["distance_km"] = km

    # Per-profile reads are the authoritative ones; they override the list pass.
    for pid, reading in st["user_distance"].items():
        if pid in by_id and not reading.get("blocked"):
            by_id[pid]["distance_km"] = reading["km"]

    added = 0
    for pid, profile in st["new_profiles"].items():
        if pid not in by_id:
            records.append(profile)
            added += 1

    backup = STATE + ".before_sync"
    with open(backup, "w") as f:
        json.dump(load_state(), f)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(records, f)
    os.replace(tmp, STATE)
    print(f"merged: {added} new profiles, backup at {backup}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "distance":
        distance(sys.argv[2] if len(sys.argv) > 2 else "mutual")
    else:
        {"run": run, "status": status, "merge": merge}[cmd]()
