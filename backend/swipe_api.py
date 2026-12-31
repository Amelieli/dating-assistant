"""Swipe-right endpoints for the dashboard.

The swipe path is *manual by design*: nothing here runs on a timer, and the
default is a dry run (a plan you can read). Only an explicit `commit` from the
dashboard sends a like, and only for the count you asked for.

    POST /swipe/plan    dry run  - who would be liked, in order
    POST /swipe/run     commit   - send N likes with human-like pacing

Pacing is the anti-alarm part: gaps are drawn from `swipe_config` (3-9s, plus
an occasional 35-90s pause), never a fixed metronome, and the batch stops the
moment Tinder answers 401/429.
"""

import logging
import os
import sys
from typing import Any, Dict, List, Optional

from flask import Blueprint, jsonify, request

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import swipe_config as cfg  # noqa: E402
import swipe_match_likes as sml  # noqa: E402

logger = logging.getLogger(__name__)

swipe_bp = Blueprint("swipe", __name__)

# Hard ceiling per triggered run. Tinder's own guides say stay in the dozens;
# this is the guard rail, not a suggestion. You still pick the real number.
MAX_PER_RUN = 60


def _load_plan(limit: int) -> List[Dict[str, Any]]:
    """The swiper's own plan - the single source of truth for who is next.

    Recs that are also in the likes-you inbox: a right swipe is an instant
    match. `limit` caps how many we surface; the pacing in _swipe handles the
    rest.
    """
    like_ids = sml.load_like_ids()
    recs = sml.load_recs()
    return sml.build_plan(like_ids, recs)[:limit]


@swipe_bp.route("/swipe/plan", methods=["POST"])
def swipe_plan():
    """Dry run: show who would be liked, without sending anything."""
    body = request.get_json(silent=True) or {}
    limit = int(body.get("limit") or 10)
    limit = max(1, min(limit, MAX_PER_RUN))

    plan = _load_plan(limit)
    return jsonify({
        "commit": False,
        "count": len(plan),
        "max_per_run": MAX_PER_RUN,
        "people": [{"id": p["id"], "name": p.get("name")} for p in plan],
    })


@swipe_bp.route("/swipe/run", methods=["POST"])
def swipe_run():
    """Send likes for the first `limit` people in the plan.

    Requires `"commit": true` - a bare POST is treated as a dry run so a stray
    click can never like someone.
    """
    body = request.get_json(silent=True) or {}
    limit = int(body.get("limit") or 10)
    limit = max(1, min(limit, MAX_PER_RUN))

    if not body.get("commit"):
        plan = _load_plan(limit)
        return jsonify({
            "commit": False,
            "count": len(plan),
            "people": [{"id": p["id"], "name": p.get("name")} for p in plan],
            "note": "add \"commit\": true to actually send these likes",
        })

    plan = _load_plan(limit)
    if not plan:
        return jsonify({"commit": True, "liked": 0, "results": []})

    results = sml._swipe(plan)
    liked = [r for r in results if r.get("ok")]
    logger.info("swipe run: %d/%d likes sent", len(liked), len(plan))
    return jsonify({
        "commit": True,
        "asked": limit,
        "liked": len(liked),
        "matched": sum(1 for r in results if r.get("matched")),
        "results": [
            {"id": r["id"], "name": r.get("name"), "ok": r.get("ok"),
             "matched": r.get("matched")}
            for r in results
        ],
    })


@swipe_bp.route("/swipe/top20", methods=["POST"])
def swipe_top20():
    """Swipe right on specific profiles from the Top 20 tab.

    The dashboard sends the list of profile IDs currently displayed.
    Requires ``"commit": true`` — a bare POST is a dry run.
    Profiles that are also in your likes-you inbox become instant matches.
    """
    body = request.get_json(silent=True) or {}
    profile_ids = body.get("ids") or []
    if not profile_ids:
        return jsonify({"error": "no profile ids provided"}), 400

    limit = min(len(profile_ids), MAX_PER_RUN)
    profile_ids = profile_ids[:limit]

    # Load the swipe-ready profile data (name + bio for each ID)
    # so we can show who we'd swipe on without hitting Tinder yet
    recs = sml.load_recs()
    by_id = {}
    for card in recs:
        user = card.get("user") or {}
        uid = user.get("_id")
        if uid:
            by_id[uid] = {"id": uid, "name": user.get("name", "?")
                         }

    # Also check likes-you inbox for instant-match flag
    like_ids = set()
    try:
        like_ids = sml.load_like_ids()
    except Exception:
        pass

    plan = []
    for pid in profile_ids:
        info = by_id.get(pid)
        if info:
            info["instant_match"] = pid in like_ids
            plan.append(info)
        else:
            # Not in current recs deck — still swipeable by ID
            plan.append({"id": pid, "name": "?", "instant_match": pid in like_ids})

    if not plan:
        return jsonify({"error": "none of the provided IDs matched"}), 404

    if not body.get("commit"):
        return jsonify({
            "commit": False,
            "count": len(plan),
            "instant_matches": sum(1 for p in plan if p.get("instant_match")),
            "people": [{"id": p["id"], "name": p["name"],
                        "instant_match": p.get("instant_match")} for p in plan],
            "note": "add \"commit\": true to actually send these likes",
        })

    # Use the same human-paced swiper the regular endpoint uses
    results = sml._swipe(plan)
    liked = [r for r in results if r.get("ok")]
    logger.info("top20 swipe: %d/%d likes sent", len(liked), len(plan))
    return jsonify({
        "commit": True,
        "asked": len(plan),
        "liked": len(liked),
        "matched": sum(1 for r in results if r.get("matched")),
        "results": [
            {"id": r["id"], "name": r.get("name"), "ok": r.get("ok"),
             "matched": r.get("matched")}
            for r in results
        ],
    })
