"""Chat endpoints for the dashboard: read a thread, draft replies, send one.

Split out of `api.py` as a blueprint so the main app stays under its line
budget and the chatbot pipeline reads as one file.

The chat path is deliberately narrow:

    GET  /chat/<match_id>           thread + suggestions
    POST /chat/<match_id>/send      send one reviewed message

Suggestions are the same code the CLI uses (`backend.chatbot.tinder_send`), so
the dashboard and the terminal can never drift apart.
"""

import logging
import os
import sys
from typing import Any, Dict

from flask import Blueprint, jsonify, request

# The Tinder client lives in the repo root, one level above `backend/`.
# `api.py` only patches sys.path inside its endpoints, which is too late for
# blueprint imports, so add the root here.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from chatbot import tinder_send as ts  # noqa: E402

logger = logging.getLogger(__name__)

chat_bp = Blueprint("chat", __name__, url_prefix="/chat")


def _error(message: str, code: int = 400):
    return jsonify({"error": message}), code


def _thread_payload(match: Dict[str, Any], count: int = 3) -> Dict[str, Any]:
    """Everything the dashboard needs to render one conversation."""
    turns = ts.build_history(match)
    person = match.get("person") or {}
    payload = {
        "match_id": match.get("id"),
        "name": person.get("name", "?"),
        "turns": turns,
        "awaits_reply": ts.awaits_reply(turns),
    }
    # Only draft when it is actually your turn: prompting for a reply you have
    # already sent is how you end up double-texting a stranger.
    if payload["awaits_reply"]:
        try:
            payload["suggestions"] = ts.suggest(match, count=count)
        except Exception as exc:  # model down or rate-limited
            logger.warning("suggest failed for %s: %s", match.get("id"), exc)
            payload["suggestions"] = []
            payload["suggest_error"] = str(exc)
    else:
        payload["suggestions"] = []
    return payload


def _match_id_for_person(person_id: str) -> str:
    """Tinder's match id is the person id concatenated with your own id."""
    return person_id + ts.my_user_id()


@chat_bp.route("/<person_id>", methods=["GET"])
def get_thread(person_id: str):
    """Thread and candidate replies for one profile.

    The dashboard knows profiles by `app_id` (a person id) but Tinder's message
    endpoints key on the match id, so the join happens here.
    """
    try:
        match_id = _match_id_for_person(person_id)
        matches = ts.fetch_matches(count=100)
        match = next((m for m in matches if m.get("id") == match_id), None)
        if not match:
            return _error("No match for that profile", 404)
        return jsonify(_thread_payload(match, count=request.args.get("count", 3, type=int)))
    except Exception as exc:
        logger.error("get_thread failed: %s", exc)
        return _error(str(exc), 500)


@chat_bp.route("/<person_id>/send", methods=["POST"])
def send(person_id: str):
    """Send one message the user has already reviewed."""
    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()
    if not text:
        return _error("No message text provided")
    if len(text) > 1000:
        return _error("Message too long")
    try:
        match_id = _match_id_for_person(person_id)
        ts.send_message(match_id, text)
        return jsonify({"status": "sent", "text": text})
    except Exception as exc:
        logger.error("send failed: %s", exc)
        return _error(str(exc), 500)
