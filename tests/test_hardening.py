"""Hardening tests for dashboard, server, poller, store, sources, notify, and config."""
import builtins
import importlib
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

import pytest

import config
import notify
import poller
import sources
import store
from conftest import Reply, job


ROOT = Path(__file__).resolve().parent.parent


# ---- dashboard.html --------------------------------------------------------

def test_dashboard_url_sanitization_noopener_sticky_errors_and_timestamps():
    html = (ROOT / "dashboard.html").read_text(encoding="utf-8")

    # safeUrl enforces http:/https: and is used for job & platform links
    assert "function safeUrl(" in html
    assert "p.protocol==='http:'||p.protocol==='https:'" in html
    assert "const url=safeUrl(j.url)" in html
    assert "const pu=safeUrl(p.u)" in html

    # All _blank links use rel='noopener noreferrer' (never bare 'noopener')
    assert "rel='noopener noreferrer'" in html
    assert not re.search(r"rel=['\"]noopener['\"]", html)

    # Sticky header and .tabs must not both pin to top:0 independently
    assert ".topbar{position:sticky;top:0" in html
    tabs_rule = re.search(r"\.tabs\{[^}]+\}", html).group(0)
    assert "position:sticky" not in tabs_rule

    # Refresh error feedback + non-OK response handling
    assert "jsonOrThrow" in html
    assert "Refresh failed:" in html

    # Last-checked times surfaced from source status .at (seconds -> ms)
    assert "v.at*1000" in html
    assert "checked '+ago(lastAt*1000)" in html


# ---- server.py -------------------------------------------------------------

@pytest.fixture
def client():
    import server
    return server.app.test_client(), server


def test_security_headers_present_on_responses(client):
    c, _ = client
    for path in ("/", "/api/jobs", "/api/sources"):
        r = c.get(path)
        assert r.status_code == 200
        assert "default-src 'self'" in r.headers.get("Content-Security-Policy", "")
        assert "frame-ancestors 'none'" in r.headers.get("Content-Security-Policy", "")
        assert r.headers.get("X-Content-Type-Options") == "nosniff"
        assert r.headers.get("X-Frame-Options") == "DENY"
        assert r.headers.get("Referrer-Policy") == "no-referrer"


@pytest.mark.parametrize("headers", [
    {},
    {"Origin": "http://localhost:%d" % config.PORT},
    {"Origin": "http://127.0.0.1:8787", "Host": "127.0.0.1:8787"},
    {"Origin": "http://[::1]:8787", "Host": "[::1]:8787"},
    {"Referer": "http://localhost:%d/" % config.PORT},
    {"Sec-Fetch-Site": "same-origin", "Origin": "http://localhost:%d" % config.PORT},
])
def test_api_refresh_allows_local_origins(client, monkeypatch, headers):
    c, server = client
    monkeypatch.setattr(server, "poll_cycle", lambda force=False: [job(1)])
    r = c.post("/api/refresh", headers=headers)
    assert r.status_code == 200
    assert r.get_json() == {"new": 1}


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
    {"Origin": ""},
    {"Origin": "http://localhost:3000"},
    {"Origin": "http://127.0.0.1:3000", "Host": "127.0.0.1:8787"},
    {"Origin": "http://user@localhost:%d" % config.PORT},
    {"Referer": "https://evil.example/attack"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
    {"Host": "evil.example:8787"},
])
def test_api_refresh_rejects_non_local_origins(client, monkeypatch, headers):
    c, server = client
    called = []
    monkeypatch.setattr(server, "poll_cycle", lambda force=False: called.append(force) or [])
    r = c.post("/api/refresh", headers=headers)
    assert r.status_code == 403
    assert called == []
    assert r.headers.get("X-Frame-Options") == "DENY"


# ---- poller.py -------------------------------------------------------------

def test_poll_cycle_is_serialized_with_cycle_lock(monkeypatch):
    poller.STATUS.clear()
    poller.FAILS.clear()
    monkeypatch.setattr(poller.notify, "alert", lambda jobs: None)

    active = 0
    max_active = 0
    guard = threading.Lock()
    entered = threading.Event()

    def slow_feed():
        nonlocal active, max_active
        with guard:
            active += 1
            max_active = max(max_active, active)
        entered.set()
        time.sleep(0.15)
        with guard:
            active -= 1
        return [job(1)]

    monkeypatch.setattr(poller, "SOURCES", [("Slow", slow_feed, 0)])
    errs = []

    def run():
        try:
            poller.poll_cycle(force=True)
        except Exception as e:
            errs.append(e)

    t1 = threading.Thread(target=run)
    t2 = threading.Thread(target=run)
    t1.start()
    entered.wait(timeout=2)
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert errs == []
    assert max_active == 1


def test_mark_fetch_happens_after_upsert_jobs(monkeypatch):
    poller.STATUS.clear()
    poller.FAILS.clear()
    monkeypatch.setattr(poller, "SOURCES", [("FeedA", lambda: [job(1)], 3600)])
    monkeypatch.setattr(poller, "_cycle_lock", threading.Lock())

    def boom(_jobs):
        raise RuntimeError("db write failed")

    monkeypatch.setattr(store, "upsert_jobs", boom)
    with pytest.raises(RuntimeError, match="db write failed"):
        poller.poll_cycle(force=True)
    assert store.last_fetch("FeedA") == 0


# ---- store.py --------------------------------------------------------------

def test_store_conn_closes_deterministically(monkeypatch):
    closed = []
    real_connect = sqlite3.connect

    class TrackingConn(sqlite3.Connection):
        def close(self):
            closed.append(True)
            return super().close()

    monkeypatch.setattr(
        sqlite3, "connect",
        lambda *a, **kw: real_connect(*a, factory=TrackingConn, **kw),
    )

    store.set_meta("k", "v")
    assert len(closed) == 1
    assert store.get_meta("k") == "v"
    assert len(closed) == 2

    with pytest.raises(RuntimeError):
        with store._conn() as c:
            c.execute("SELECT 1")
            raise RuntimeError("abort")
    assert len(closed) == 3


def test_store_init_skips_rescan_once_seen_keys_populated(tmp_path, monkeypatch):
    db_path = str(tmp_path / "migrate.db")
    monkeypatch.setattr(store, "DB", db_path)

    # Pre-create legacy DB with jobs and no seen_keys
    with sqlite3.connect(db_path) as c:
        c.execute("""CREATE TABLE jobs(
            id TEXT PRIMARY KEY, title TEXT, company TEXT, url TEXT, date INTEGER,
            tags TEXT, salary TEXT, loc TEXT, descr TEXT, src TEXT, domain TEXT,
            first_seen INTEGER)""")
        c.execute(
            "INSERT INTO jobs VALUES('j1','Python Dev','Acme','https://example.com/1',1,'[]',NULL,'Remote','','S','code',1)"
        )

    store.init()
    with store._conn() as c:
        keys_count = c.execute("SELECT COUNT(*) FROM seen_keys").fetchone()[0]
    assert keys_count >= 1

    # Insert another row directly without updating seen_keys; next init() must not rescan jobs
    with store._conn() as c:
        c.execute(
            "INSERT INTO jobs VALUES('j2','Unique Role','BetaCo','https://example.com/2',1,'[]',NULL,'Remote','','S','code',1)"
        )

    store.init()
    with store._conn() as c:
        has_beta = c.execute("SELECT 1 FROM seen_keys WHERE key=?",
                             (store.content_key("Unique Role", "BetaCo"),)).fetchone()
    assert has_beta is None


# ---- sources.py ------------------------------------------------------------

def test_strip_html_handles_single_and_double_escaped_markup():
    assert sources.strip_html("&lt;p&gt;Hello&lt;/p&gt;") == "Hello"
    assert sources.strip_html("&amp;lt;b&amp;gt;Bold&amp;lt;/b&amp;gt; &amp;amp; plain") == "Bold & plain"
    out = sources.strip_html("&amp;lt;script&amp;gt;alert(1)&amp;lt;/script&amp;gt;ok")
    assert "<script" not in out and "ok" in out


def test_remoteok_non_list_payload_raises(web):
    web("remoteok.com/api", {"error": "rate limit"})
    with pytest.raises(RuntimeError):
        sources.src_remoteok()


def test_upwork_errors_payload_returns_empty(web, monkeypatch):
    monkeypatch.setattr(config, "UPWORK_ACCESS_TOKEN", "utok")
    web("api.upwork.com", {
        "errors": [{"message": "forbidden"}],
        "data": {"marketplaceJobPostingsSearch": {"edges": [
            {"node": {"title": "Should be ignored", "ciphertext": "~01"}}
        ]}},
    })
    assert sources.src_upwork() == []


def test_upwork_non_dict_payload_returns_empty(web, monkeypatch):
    monkeypatch.setattr(config, "UPWORK_ACCESS_TOKEN", "utok")
    web("api.upwork.com", ["not-a-dict"])
    assert sources.src_upwork() == []


# ---- notify.py -------------------------------------------------------------

@pytest.mark.parametrize("bad_sid", [
    "bad",
    "ZZ1234567890",
    "AC123/../../evil",
    "AC123?x=1",
    "AC123#frag",
    "AC 123",
    "ACxyz\n",
])
def test_send_sms_rejects_invalid_twilio_sid(monkeypatch, bad_sid):
    import requests
    calls = []
    monkeypatch.setattr(requests, "post", lambda *a, **kw: calls.append(a) or Reply({}))
    monkeypatch.setattr(config, "TWILIO_SID", bad_sid)
    monkeypatch.setattr(config, "TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setattr(config, "TWILIO_FROM", "+15550001")
    monkeypatch.setattr(config, "TWILIO_TO", "+15550002")

    assert notify.send_sms([job(1)]) is False
    assert calls == []


def test_send_sms_accepts_standard_twilio_sid(monkeypatch):
    import requests
    calls = []
    monkeypatch.setattr(requests, "post", lambda url, **kw: calls.append(url) or Reply({}))
    sid = "AC" + "a1b2c3d4" * 4
    monkeypatch.setattr(config, "TWILIO_SID", sid)
    monkeypatch.setattr(config, "TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setattr(config, "TWILIO_FROM", "+15550001")
    monkeypatch.setattr(config, "TWILIO_TO", "+15550002")

    assert notify.send_sms([job(1)]) is True
    assert calls == ["https://api.twilio.com/2010-04-01/Accounts/%s/Messages.json" % sid]


# ---- config.py -------------------------------------------------------------

def test_config_int_parsing_min_poll_interval_and_dotenv_fallback(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "POLL_INTERVAL=60\n"
        "PORT='9090'\n"
        "export SMTP_USER=\"from_dotenv@example.com\"\n",
        encoding="utf-8",
    )

    real_import = builtins.__import__

    def no_dotenv(name, *args, **kwargs):
        if name == "dotenv":
            raise ImportError("no dotenv")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(os, "environ", {})
    os.environ["NOTIFY_EMAIL_TO"] = "preset@example.com"
    monkeypatch.setattr(builtins, "__import__", no_dotenv)

    try:
        reloaded = importlib.reload(config)
        # Verify fallback load_dotenv parses .env without overwriting preset env vars
        assert reloaded.load_dotenv(str(env_file)) is True
        assert os.environ["SMTP_USER"] == "from_dotenv@example.com"
        assert os.environ["NOTIFY_EMAIL_TO"] == "preset@example.com"

        reloaded = importlib.reload(config)
        assert reloaded.POLL_INTERVAL == 300       # clamped from 60 -> 300
        assert reloaded.PORT == 9090
        assert reloaded.SMTP_USER == "from_dotenv@example.com"

        # Invalid ints and out-of-range ports fall back cleanly
        os.environ["POLL_INTERVAL"] = "not-an-int"
        os.environ["PORT"] = "99999"
        reloaded = importlib.reload(config)
        assert reloaded.POLL_INTERVAL == 1200
        assert reloaded.PORT == 8787

        os.environ["PORT"] = "bad"
        os.environ["POLL_INTERVAL"] = "-50"
        reloaded = importlib.reload(config)
        assert reloaded.POLL_INTERVAL == 300
        assert reloaded.PORT == 8787
    finally:
        monkeypatch.undo()
        importlib.reload(config)
