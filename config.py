"""Load configuration from .env (if present) and the environment."""
import os

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(path=None, **_kw):
        """Minimal .env fallback when python-dotenv is not installed."""
        if not path or not os.path.isfile(path):
            return False
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                    v = v[1:-1]
                if k and k not in os.environ:
                    os.environ[k] = v
        return True

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

def _get(k, d=""):
    return (os.environ.get(k) or d).strip()

def _int(k, default, minimum=None, maximum=None):
    raw = _get(k)
    if not raw:
        val = default
    else:
        try:
            val = int(raw)
        except ValueError:
            val = default
    if minimum is not None and val < minimum:
        val = minimum
    if maximum is not None and val > maximum:
        val = maximum
    return val

def _port(k, default=8787):
    val = _int(k, default)
    return val if 1 <= val <= 65535 else default

MIN_POLL_INTERVAL = 300
POLL_INTERVAL = _int("POLL_INTERVAL", 1200, minimum=MIN_POLL_INTERVAL)
PORT = _port("PORT", 8787)

# Personal fit scoring (fit.py): instant alert only at/above the threshold;
# the rest wait for the digest/dashboard. Rate floor 0 = unset (known rates
# then score neutrally). Scoring never auto-applies to anything.
FIT_ALERT_THRESHOLD = _int("FIT_ALERT_THRESHOLD", 70, minimum=0, maximum=100)
try:
    FIT_RATE_FLOOR_USD_HR = max(0.0, float(_get("FIT_RATE_FLOOR_USD_HR") or 0))
except ValueError:
    FIT_RATE_FLOOR_USD_HR = 0.0

# Generic client identity. We never put the user's personal email/name in
# outbound User-Agent headers (privacy); job boards only need a stable UA.
USER_AGENT = "gig-radar/1.0 (personal job aggregator)"

SMTP_USER = _get("SMTP_USER")
SMTP_APP_PASSWORD = _get("SMTP_APP_PASSWORD")
NOTIFY_EMAIL_TO = _get("NOTIFY_EMAIL_TO") or SMTP_USER

TWILIO_SID = _get("TWILIO_SID")
TWILIO_AUTH_TOKEN = _get("TWILIO_AUTH_TOKEN")
TWILIO_FROM = _get("TWILIO_FROM")
TWILIO_TO = _get("TWILIO_TO")

REDDIT_CLIENT_ID = _get("REDDIT_CLIENT_ID")
REDDIT_CLIENT_SECRET = _get("REDDIT_CLIENT_SECRET")
FREELANCER_OAUTH_TOKEN = _get("FREELANCER_OAUTH_TOKEN")
UPWORK_ACCESS_TOKEN = _get("UPWORK_ACCESS_TOKEN")

def email_enabled():
    return bool(SMTP_USER and SMTP_APP_PASSWORD and NOTIFY_EMAIL_TO)

def sms_enabled():
    return bool(TWILIO_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM and TWILIO_TO)
