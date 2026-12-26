"""Tracker + proposal drafts: resume facts only, never auto-apply/send."""
import json
import os

import proposal
import store

JOB = {"id": "job-1", "title": "API penetration test for a fintech app",
       "company": "ExampleCo", "url": "https://example.com/gig/1",
       "tags": ["api security", "burp"], "desc": "OWASP API testing, remote",
       "salary": "", "loc": "Remote", "src": "test", "dom": "other"}


def _facts():
    facts, source = proposal.load_facts(proposal.EXAMPLE_PROFILE)
    assert source == "profile.example.json"
    return facts


def _seed():
    store.upsert_jobs([dict(JOB, date=1)])


def test_draft_claims_only_resume_facts():
    draft = proposal.draft_proposal(JOB, _facts())
    assert "Offensive Security Consultant" in draft
    assert "Web/API security" in draft          # matched from the gig
    assert "mobile security" not in draft       # not asked for, not claimed
    assert "CEH v12" in draft
    assert "Currently in progress (not yet held): HTB COAE, HTB CPTS" in draft
    # Unknowns stay placeholders; nothing is invented.
    for ph in ("[your rate]", "[your timeline]", "[your start date]"):
        assert ph in draft
    for invented in ("%", "clients", "guarantee", "years of experience in API"):
        assert invented not in draft


def test_draft_with_empty_facts_invents_nothing():
    draft = proposal.draft_proposal(JOB, {})
    assert "[your role]" in draft and "[your name]" in draft
    assert "CEH" not in draft and "Alvarez" not in draft


def test_saved_answers_and_followup_draft():
    facts = _facts()
    answers = proposal.saved_answers(facts)
    assert answers["rate"] == "[your rate]"
    assert "Udupi" in answers["location"]
    text = proposal.followup_draft(JOB, facts, 6)
    assert "6 days ago" in text and "Divith D Shetty" in text


def test_tracker_lifecycle_and_followup_reminders():
    _seed()
    now = 1_700_000_000
    row = store.tracker_set("job-1", status="draft", proposal="d", now=now)
    assert row["follow_up_at"] is None and row["applied_at"] is None
    row = store.tracker_set("job-1", status="applied", now=now)
    assert row["applied_at"] == now
    assert row["follow_up_at"] == now + 5 * 86400
    assert store.due_followups(now=now + 4 * 86400) == []
    due = store.due_followups(now=now + 5 * 86400)
    assert [d["job_id"] for d in due] == ["job-1"]
    assert due[0]["title"] == JOB["title"] and due[0]["days_since_applied"] == 5
    row = store.tracker_set("job-1", status="interview", now=now + 6 * 86400)
    assert row["follow_up_at"] == now + 9 * 86400
    assert row["applied_at"] == now  # first applied time is kept
    row = store.tracker_set("job-1", status="won", now=now + 7 * 86400)
    assert row["follow_up_at"] is None
    assert store.due_followups(now=now + 30 * 86400) == []
    try:
        store.tracker_set("job-1", status="auto-applied")
        raise AssertionError("invalid status accepted")
    except ValueError:
        pass


def test_api_proposal_is_draft_only_and_tracker_records_manual_status():
    _seed()
    import server
    c = server.app.test_client()
    r = c.post("/api/proposal", json={"job_id": "job-1"})
    assert r.status_code == 200
    data = r.get_json()
    assert data["sent"] is False and data["auto_apply"] is False
    assert data["tracker"]["status"] == "draft"
    assert "[your rate]" in data["draft"]
    assert data["answers"]["rate"] == "[your rate]"
    assert c.post("/api/proposal", json={"job_id": "nope"}).status_code == 404
    r = c.post("/api/tracker", json={"job_id": "job-1", "status": "applied"})
    assert r.get_json()["tracker"]["status"] == "applied"
    assert c.post("/api/tracker",
                  json={"job_id": "job-1", "status": "bogus"}).status_code == 400
    # Cross-site POSTs are refused, same as /api/refresh.
    r = c.post("/api/tracker", json={"job_id": "job-1", "status": "lost"},
               headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert c.get("/api/tracker").get_json()["tracker"][0]["status"] == "applied"
    assert c.get("/api/followups").get_json()["followups"] == []


def test_no_send_or_apply_code_path():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("proposal.py",):
        src = open(os.path.join(here, name), encoding="utf-8").read()
        for banned in ("requests", "urllib", "smtplib", "socket", "http"):
            assert banned not in src, (name, banned)
    server_src = open(os.path.join(here, "server.py"), encoding="utf-8").read()
    assert "/api/apply" not in server_src and "/api/send" not in server_src
    dash = open(os.path.join(here, "dashboard.html"), encoding="utf-8").read()
    assert "Draft only - not sent" in dash
    json.load(open(os.path.join(here, "profile.example.json"),
                   encoding="utf-8"))
