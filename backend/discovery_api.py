"""Discovery endpoint — trigger the chatbot automation from the dashboard.

    POST /discovery/run     run one batch (up to 10 conversations)

Runs synchronously so the UI gets a result. Each call sends at most one
message per awaiting conversation. The button in the dashboard calls this.
"""

import logging
import os
import subprocess
import sys

from flask import Blueprint, jsonify

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

logger = logging.getLogger(__name__)

discovery_bp = Blueprint("discovery", __name__, url_prefix="/discovery")


@discovery_bp.route("/run", methods=["POST"])
def run_discovery():
    """Kick off one discovery batch (up to 10 conversations).

    Runs discovery.py in a subprocess so a long batch doesn't time out
    the HTTP request. Returns immediately with the PID.
    """
    script = os.path.join(_ROOT, "discovery.py")
    if not os.path.exists(script):
        return jsonify({"error": "discovery.py not found"}), 500

    venv_python = os.path.join(_ROOT, ".venv", "bin", "python")

    try:
        result = subprocess.run(
            [venv_python, script, "--limit", "10"],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            timeout=600,  # 10 minutes max for 10 conversations
        )
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Discovery timed out after 10 minutes"}), 504
    except FileNotFoundError:
        # venv python not found, try system python
        try:
            result = subprocess.run(
                [sys.executable, script, "--limit", "10"],
                cwd=_ROOT,
                capture_output=True,
                text=True,
                timeout=600,
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    if result.returncode != 0:
        logger.error("discovery failed: %s", result.stderr[-500:])
        return jsonify({
            "error": "Discovery script failed",
            "detail": result.stderr[-300:],
        }), 500

    # Parse the output to extract sent/skipped counts
    sent = 0
    skipped = 0
    for line in result.stdout.splitlines():
        if "Sent:" in line and "Skipped:" in line:
            parts = line.split()
            for i, p in enumerate(parts):
                if p == "Sent:" and i + 1 < len(parts):
                    try:
                        sent = int(parts[i + 1])
                    except ValueError:
                        pass
                if p == "Skipped:" and i + 1 < len(parts):
                    try:
                        skipped = int(parts[i + 1])
                    except ValueError:
                        pass

    # Include the last few lines of output so the UI can show what happened
    tail = "\n".join(result.stdout.splitlines()[-20:])

    return jsonify({
        "status": "ok",
        "sent": sent,
        "skipped": skipped,
        "tail": tail,
    })
