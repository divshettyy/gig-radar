"""SQLite persistence: jobs + source fetch timestamps."""
import os
import re
import json
import sqlite3
import threading
import time
import contextlib

DB = os.path.join(os.path.dirname(__file__), "gigradar.db")
_lock = threading.Lock()

@contextlib.contextmanager
def _conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()

def init():
    with _lock, _conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, title TEXT, company TEXT, url TEXT, date INTEGER,
            tags TEXT, salary TEXT, loc TEXT, descr TEXT, src TEXT, domain TEXT,
            first_seen INTEGER)""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_jobs_date ON jobs(date DESC, first_seen DESC)")
        c.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, val TEXT)")
        # Application tracker: Vin's manual pipeline. Rows are created only by
        # his dashboard actions -- nothing here applies or sends anything.
        c.execute("""CREATE TABLE IF NOT EXISTS applications(
            job_id TEXT PRIMARY KEY, status TEXT, proposal TEXT, notes TEXT,
            applied_at INTEGER, follow_up_at INTEGER,
            created_at INTEGER, updated_at INTEGER)""")
        # Cross-feed duplicate detection: the same gig is often posted on
        # several feeds under different ids.
        c.execute("CREATE TABLE IF NOT EXISTS seen_keys(key TEXT PRIMARY KEY)")
        if not c.execute("SELECT 1 FROM seen_keys LIMIT 1").fetchone():
            for r in c.execute("SELECT title, company, url FROM jobs").fetchall():
                for k in (content_key(r["title"], r["company"]), url_key(r["url"])):
                    if k:
                        c.execute("INSERT OR IGNORE INTO seen_keys(key) VALUES(?)", (k,))

_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_NOISE = re.compile(r"\b(remote|worldwide|freelance|contract|full[- ]?time|part[- ]?time|m/f/d|f/m/d)\b")

_CO_SUFFIX = re.compile(r"\s(inc|llc|ltd|limited|gmbh|corp|corporation|co|company|pvt|plc|ag|bv|sa)$")

def _company_norm(company):
    c = _NON_ALNUM.sub(" ", str(company or "").lower()).strip()
    # strip trailing legal suffixes ("Acme Inc" == "Acme"), repeatedly ("Acme Pvt Ltd")
    prev = None
    while prev != c:
        prev, c = c, _CO_SUFFIX.sub("", c)
    return c

def content_key(title, company):
    """Normalised (company, title) identity used to collapse cross-posted gigs."""
    t = _NON_ALNUM.sub(" ", _NOISE.sub(" ", str(title or "").lower())).strip()
    c = _company_norm(company)
    return (c + "|" + t) if (t and c) else ""

_TRACKING = re.compile(r"^(utm_.*|ref|ref_src|source|src|fbclid|gclid|mc_.*)$", re.I)

def url_key(url):
    """Canonical form of a posting URL (scheme/www/fragment/trailing slash and
    tracking params stripped) so the same gig linked from two feeds collapses
    even when title/company text differs. Returns "" for non-http or empty urls."""
    from urllib.parse import urlsplit, parse_qsl, urlencode
    u = str(url or "").strip()
    if not u.lower().startswith(("http://", "https://")):
        return ""
    sp = urlsplit(u)
    host = sp.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    path = sp.path.rstrip("/")
    q = sorted((k, v) for k, v in parse_qsl(sp.query) if not _TRACKING.match(k))
    if not host or (not path and not q):
        return ""          # bare homepage links identify nothing
    return "url:" + host + path + ("?" + urlencode(q) if q else "")

def get_meta(key, default=None):
    with _lock, _conn() as c:
        r = c.execute("SELECT val FROM meta WHERE key=?", (key,)).fetchone()
        return r["val"] if r else default

def set_meta(key, val):
    with _lock, _conn() as c:
        c.execute("INSERT INTO meta(key,val) VALUES(?,?) "
                  "ON CONFLICT(key) DO UPDATE SET val=excluded.val", (key, str(val)))

def last_fetch(src):
    v = get_meta("fetch:" + src)
    return int(v) if v else 0

def mark_fetch(src):
    set_meta("fetch:" + src, int(time.time()))

def seeded():
    return get_meta("seeded") == "1"

def mark_seeded():
    set_meta("seeded", "1")

def upsert_jobs(jobs):
    """Insert jobs not already stored. Returns the list that were new."""
    now = int(time.time())
    fresh = []
    with _lock, _conn() as c:
        for j in jobs:
            if not j.get("id"):
                continue
            exists = c.execute("SELECT 1 FROM jobs WHERE id=?", (j["id"],)).fetchone()
            if exists:
                continue
            keys = [k for k in (content_key(j.get("title"), j.get("company")),
                                url_key(j.get("url"))) if k]
            if any(c.execute("SELECT 1 FROM seen_keys WHERE key=?", (k,)).fetchone()
                   for k in keys):
                continue  # same gig already stored/alerted via another feed
            for k in keys:
                c.execute("INSERT OR IGNORE INTO seen_keys(key) VALUES(?)", (k,))
            c.execute("""INSERT INTO jobs
                (id,title,company,url,date,tags,salary,loc,descr,src,domain,first_seen)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (j["id"], j.get("title", ""), j.get("company", ""), j.get("url", ""),
                 int(j.get("date") or 0), json.dumps(j.get("tags") or []),
                 j.get("salary"), j.get("loc", ""), j.get("desc", ""),
                 j.get("src", ""), j.get("domain", "other"), now))
            fresh.append(j)
    return fresh

RETENTION_DAYS = 60

def prune(days=RETENTION_DAYS):
    """Delete jobs first seen more than `days` ago so the DB and the dashboard
    query stay small. seen_keys is deliberately kept: a pruned gig that gets
    re-listed on a feed is still recognised as a duplicate and never re-alerts.
    Returns the number of rows removed."""
    cutoff = int(time.time()) - int(days) * 86400
    with _lock, _conn() as c:
        return c.execute("DELETE FROM jobs WHERE first_seen < ?", (cutoff,)).rowcount

def recent(limit=400):
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY date DESC, first_seen DESC "
                         "LIMIT ?", (limit,)).fetchall()
    out = []
    cutoff = int(time.time()) - 24 * 3600
    for r in rows:
        out.append({
            "id": r["id"], "title": r["title"], "company": r["company"], "url": r["url"],
            "date": r["date"], "tags": json.loads(r["tags"] or "[]"), "salary": r["salary"],
            "loc": r["loc"], "desc": r["descr"], "src": r["src"], "dom": r["domain"],
            "isNew": r["first_seen"] >= cutoff,
        })
    try:
        import fit
        fit.annotate(out)
    except Exception:
        pass  # dashboard must still load if scoring ever breaks
    return out

# --- Application tracker + follow-up reminders (manual pipeline only) ---
TRACKER_STATUSES = ("saved", "draft", "applied", "interview", "won", "lost",
                    "skipped")
# Days until a follow-up reminder is due after entering a status, unless Vin
# sets follow_up_at himself. Terminal/skipped rows never remind.
_FOLLOW_UP_DAYS = {"applied": 5, "interview": 3}


def _tracker_row(r):
    return {"job_id": r["job_id"], "status": r["status"],
            "proposal": r["proposal"] or "", "notes": r["notes"] or "",
            "applied_at": r["applied_at"], "follow_up_at": r["follow_up_at"],
            "created_at": r["created_at"], "updated_at": r["updated_at"]}


def tracker_get(job_id):
    with _lock, _conn() as c:
        r = c.execute("SELECT * FROM applications WHERE job_id=?",
                      (str(job_id),)).fetchone()
    return _tracker_row(r) if r else None


def tracker_list():
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM applications "
                         "ORDER BY updated_at DESC").fetchall()
    return [_tracker_row(r) for r in rows]


def tracker_set(job_id, status=None, proposal=None, notes=None,
                follow_up_at=None, now=None):
    """Create/update one tracker row. Status is Vin's manual record of what
    HE did on the source site; setting "applied" sends nothing."""
    if status is not None and status not in TRACKER_STATUSES:
        raise ValueError("status must be one of %s" % (TRACKER_STATUSES,))
    now = int(time.time()) if now is None else int(now)
    existing = tracker_get(job_id) or {}
    status = status or existing.get("status") or "saved"
    applied_at = existing.get("applied_at")
    if status == "applied" and not applied_at:
        applied_at = now
    if follow_up_at is None:
        if status in _FOLLOW_UP_DAYS and existing.get("status") != status:
            follow_up_at = now + _FOLLOW_UP_DAYS[status] * 86400
        elif status in ("won", "lost", "skipped"):
            follow_up_at = None
        else:
            follow_up_at = existing.get("follow_up_at")
    row = {"job_id": str(job_id), "status": status,
           "proposal": existing.get("proposal", "") if proposal is None else proposal,
           "notes": existing.get("notes", "") if notes is None else notes,
           "applied_at": applied_at, "follow_up_at": follow_up_at,
           "created_at": existing.get("created_at") or now, "updated_at": now}
    with _lock, _conn() as c:
        c.execute("""INSERT INTO applications
            (job_id,status,proposal,notes,applied_at,follow_up_at,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(job_id) DO UPDATE SET status=excluded.status,
              proposal=excluded.proposal, notes=excluded.notes,
              applied_at=excluded.applied_at,
              follow_up_at=excluded.follow_up_at,
              updated_at=excluded.updated_at""",
            (row["job_id"], row["status"], row["proposal"], row["notes"],
             row["applied_at"], row["follow_up_at"], row["created_at"],
             row["updated_at"]))
    return row


def due_followups(now=None):
    """Tracker rows whose follow-up reminder is due (applied/interview only),
    oldest first, joined with the job title/company/url when still stored."""
    now = int(time.time()) if now is None else int(now)
    with _lock, _conn() as c:
        rows = c.execute(
            """SELECT a.*, j.title, j.company, j.url FROM applications a
               LEFT JOIN jobs j ON j.id = a.job_id
               WHERE a.follow_up_at IS NOT NULL AND a.follow_up_at <= ?
                 AND a.status IN ('applied','interview')
               ORDER BY a.follow_up_at ASC""", (now,)).fetchall()
    out = []
    for r in rows:
        d = _tracker_row(r)
        d.update({"title": r["title"] or "", "company": r["company"] or "",
                  "url": r["url"] or "",
                  "days_since_applied": (
                      max(0, (now - r["applied_at"]) // 86400)
                      if r["applied_at"] else None)})
        out.append(d)
    return out


def job_by_id(job_id):
    with _lock, _conn() as c:
        r = c.execute("SELECT * FROM jobs WHERE id=?", (str(job_id),)).fetchone()
    if not r:
        return None
    return {"id": r["id"], "title": r["title"], "company": r["company"],
            "url": r["url"], "tags": json.loads(r["tags"] or "[]"),
            "salary": r["salary"], "loc": r["loc"], "desc": r["descr"],
            "src": r["src"], "dom": r["domain"]}
