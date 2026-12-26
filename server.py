"""Serves the local dashboard and runs the poll loop in a background thread.
Run:  python server.py   ->  http://localhost:<PORT>
"""
import os
import threading
import time
from urllib.parse import urlsplit

from flask import Flask, jsonify, request, send_from_directory

import config
import store
from poller import poll_cycle, STATUS

app = Flask(__name__)
HERE = os.path.dirname(__file__)
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)


def _split_host(netloc):
    if not netloc:
        return "", None
    try:
        sp = urlsplit("http://" + netloc)
        if sp.username or sp.password:
            return "", None
        return (sp.hostname or "").lower(), sp.port
    except ValueError:
        return "", None


def _valid_local_url(raw, host_port):
    try:
        sp = urlsplit(raw)
    except ValueError:
        return False
    if sp.scheme not in ("http", "https") or sp.username or sp.password:
        return False
    if (sp.hostname or "").lower() not in _LOCAL_HOSTS:
        return False
    if host_port is not None:
        return sp.port == host_port
    return sp.port in (None, config.PORT)


def _is_local_request():
    host_name, host_port = _split_host(request.host)
    if host_name not in _LOCAL_HOSTS:
        return False
    sfs = request.headers.get("Sec-Fetch-Site")
    if sfs and sfs not in ("same-origin", "none"):
        return False
    origin = request.headers.get("Origin")
    if origin is not None:
        return _valid_local_url(origin, host_port)
    referer = request.headers.get("Referer")
    if referer is not None:
        return _valid_local_url(referer, host_port)
    return True


@app.after_request
def _security_headers(resp):
    resp.headers.setdefault("Content-Security-Policy", _CSP)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    return resp

@app.route("/")
def index():
    return send_from_directory(HERE, "dashboard.html")

@app.route("/api/jobs")
def api_jobs():
    return jsonify(store.recent(400))

@app.route("/api/sources")
def api_sources():
    return jsonify({
        "status": STATUS,
        "email": config.email_enabled(),
        "sms": config.sms_enabled(),
        "interval": config.POLL_INTERVAL,
    })

@app.route("/api/tracker", methods=["GET", "POST"])
def api_tracker():
    """Manual application tracker. POST only records what Vin did himself;
    there is deliberately no apply/send endpoint anywhere in this app."""
    if request.method == "GET":
        return jsonify({"tracker": store.tracker_list(),
                        "statuses": list(store.TRACKER_STATUSES)})
    if not _is_local_request():
        return jsonify({"error": "forbidden"}), 403
    data = request.get_json(silent=True) or {}
    if not data.get("job_id"):
        return jsonify({"error": "job_id required"}), 400
    try:
        row = store.tracker_set(
            data["job_id"], status=data.get("status"),
            proposal=data.get("proposal"), notes=data.get("notes"),
            follow_up_at=data.get("follow_up_at"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"tracker": row, "sent": False, "auto_apply": False})

@app.route("/api/proposal", methods=["POST"])
def api_proposal():
    """Draft a proposal from resume facts only and save it as a tracker
    draft. Returns text for Vin to review/paste -- never sent anywhere."""
    if not _is_local_request():
        return jsonify({"error": "forbidden"}), 403
    data = request.get_json(silent=True) or {}
    job = store.job_by_id(data.get("job_id") or "")
    if not job:
        return jsonify({"error": "unknown job_id"}), 404
    import proposal
    facts, source = proposal.load_facts()
    draft = proposal.draft_proposal(job, facts)
    existing = store.tracker_get(job["id"]) or {}
    status = existing.get("status")
    row = store.tracker_set(job["id"],
                            status=status if status not in (None, "saved") else "draft",
                            proposal=draft)
    return jsonify({"draft": draft, "tracker": row, "facts_source": source,
                    "answers": proposal.saved_answers(facts),
                    "sent": False, "auto_apply": False})

@app.route("/api/followups")
def api_followups():
    """Due follow-up reminders with a draft text each (draft only)."""
    import proposal
    facts, _source = proposal.load_facts()
    due = store.due_followups()
    for d in due:
        d["followup_draft"] = proposal.followup_draft(
            d, facts, d.get("days_since_applied"))
    return jsonify({"followups": due, "sent": False, "auto_apply": False})

@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    if not _is_local_request():
        return jsonify({"error": "forbidden"}), 403
    fresh = poll_cycle(force=True)
    return jsonify({"new": len(fresh)})

def loop():
    while True:
        try:
            poll_cycle(force=False)
        except Exception as e:
            print("[loop] error:", e)
        # Wake often: per-source TTLs (poller/sources.py) already throttle the
        # actual fetches, so a short tick costs nothing but cuts alert latency
        # for the 15-minute authenticated sources.
        time.sleep(max(60, min(300, config.POLL_INTERVAL)))

if __name__ == "__main__":
    store.init()
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    print("Gig Radar running at http://localhost:%d  (email=%s sms=%s)" % (
        config.PORT, config.email_enabled(), config.sms_enabled()))
    app.run(host="127.0.0.1", port=config.PORT, debug=False, use_reloader=False)
