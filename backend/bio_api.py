"""Bio optimizer API — expose the pipeline to the dashboard.

    POST /bio/analyze     analyze a raw profile and return the full report
"""

import logging
import os
import sys

from flask import Blueprint, jsonify, request

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from bio_optimizer import generate_bios, interview  # noqa: E402

logger = logging.getLogger(__name__)

bio_bp = Blueprint("bio", __name__, url_prefix="/bio")


@bio_bp.route("/analyze", methods=["POST"])
def analyze():
    """Run the full bio optimization pipeline on raw profile text."""
    body = request.get_json(silent=True) or {}
    raw_text = (body.get("text") or "").strip()
    if not raw_text:
        return jsonify({"error": "No profile text provided"}), 400
    if len(raw_text) > 2000:
        return jsonify({"error": "Profile text too long (max 2000 chars)"}), 400

    try:
        profile = interview(raw_text)
        report = generate_bios(profile)
        return jsonify({
            "profile": {
                "age": profile.age,
                "height": profile.height,
                "location": profile.location,
                "job": profile.job,
                "hobbies": profile.hobbies,
                "pets": profile.pets,
                "relationship_goal": profile.relationship_goal,
            },
            "dealbreakers": {
                "warnings": report.dealbreakers.warnings,
                "neutral": report.dealbreakers.neutral,
                "strengths": report.dealbreakers.strengths,
            },
            "unique_details": [
                {"fact": d.fact, "hook_strength": d.hook_strength}
                for d in report.unique_details
            ],
            "variants": [
                {
                    "lens": v.lens,
                    "text": v.text,
                    "target_persona": v.target_persona,
                    "uniqueness_score": v.uniqueness_score,
                }
                for v in report.variants
            ],
            "communal_score": report.communal_score,
        })
    except Exception as exc:
        logger.error("bio analyze failed: %s", exc)
        return jsonify({"error": str(exc)}), 500
