"""Personal fit scoring for Vin: is this gig worth an instant alert?

Pure stdlib, no network, no side effects. Scoring only *ranks and alerts* --
it never applies, sends a proposal, or contacts anyone. Applying is always
Vin's manual decision on the source site.

Score = skills (<=55) + remote eligibility (<=20) + rate vs floor (<=15)
      + contract/timezone shape (<=10), clamped to 0..100, with hard caps:
a gig Vin cannot legally/practically take (onsite, region-locked away from
India, citizenship/clearance-gated) caps at 25 however good the skills match,
and a known rate below his floor caps at 49. Caps keep "instant alert"
(>= threshold, default 70) honest: a capped gig can never cross it.
"""
import re
from dataclasses import dataclass

DEFAULT_THRESHOLD = 70
INELIGIBLE_CAP = 25
BELOW_FLOOR_CAP = 49


@dataclass(frozen=True)
class Profile:
    """Vin's fit profile. rate_floor_usd_hr=0 means "no floor set": a known
    rate then scores neutrally instead of being judged against an invented
    number. Set FIT_RATE_FLOOR_USD_HR / FIT_ALERT_THRESHOLD in .env."""
    rate_floor_usd_hr: float = 0.0
    threshold: int = DEFAULT_THRESHOLD

    @classmethod
    def from_config(cls):
        import config  # lazy: keep this module importable without .env
        return cls(rate_floor_usd_hr=float(getattr(config, "FIT_RATE_FLOOR_USD_HR", 0) or 0),
                   threshold=int(getattr(config, "FIT_ALERT_THRESHOLD", DEFAULT_THRESHOLD)))


# (label, max points, keywords). A keyword in the title is worth more than
# one buried in the description; extra distinct keywords add a breadth bonus.
_SKILLS = [
    ("offensive security", 24, [
        "penetration test", "pentest", "pen test", "offensive security",
        "red team", "red-team", "vulnerability assessment", "vuln assessment",
        "bug bounty", "exploit development", "security consultant",
        "security engineer", "security researcher", "application security",
        "appsec", "product security", "ethical hack"]),
    ("Web/API security", 16, [
        "web application security", "web app security", "api security",
        "owasp", "burp suite", "burp", "graphql security", "web security",
        "api testing", "web penetration", "api penetration"]),
    ("mobile security", 12, [
        "mobile security", "android security", "ios security",
        "mobile penetration", "android penetration", "ios penetration",
        "masvs", "frida", "mobile app security"]),
    ("AI security", 12, [
        "ai security", "llm security", "prompt injection", "ml security",
        "ai red team", "llm red team", "model security", "genai security"]),
    ("Python automation", 9, [
        "python", "automation script", "security automation",
        "python automation", "scripting"]),
]
_SKILL_CAP = 55

# Title-level roles that are not Vin's work. Only penalised when the title
# carries no offensive-security signal of its own ("Security Engineer, SOC
# tooling" is fine; "SOC Analyst" alone is a different job).
_OFF_PROFILE_TITLE = re.compile(
    r"\b(soc analyst|security operations cent|sales|marketing|recruit|"
    r"content writer|copywriter|data entry|customer support|graphic design|"
    r"ui designer|ux designer|accountant|bookkeep|virtual assistant)\b", re.I)

_ELIGIBLE = re.compile(
    r"\b(worldwide|anywhere|global(?:ly)? remote|remote[- ]first|"
    r"india|apac|asia[- ]pacific|work from anywhere)\b", re.I)
# Explicit restrictions, searched in title+loc+desc. Deliberately phrase-level
# so "our US team" in a description does not lock Vin out.
_INELIGIBLE = [
    (re.compile(r"\b(us|usa|u\.s\.|united states|eu|europe|uk|united kingdom|"
                r"canada|latam|latin america|americas|emea|australia|germany|"
                r"france|netherlands|ireland|spain|poland|brazil|mexico)"
                r"[- ]only\b", re.I), "region-locked remote"),
    (re.compile(r"\bremote\b[^.\n]{0,30}\b(us|usa|u\.s\.a?|eu|uk|canada|"
                r"europe|latam|emea)\b(?!\s*(?:team|based company|hours|time ?zone))",
                re.I), "region-locked remote"),
    (re.compile(r"\bmust (?:be|reside|live|be based|be located) (?:in|within) "
                r"(?!india\b)[a-z]", re.I), "must be based outside India"),
    (re.compile(r"\b(?:authorized|authorised|eligible) to work in (?:the )?"
                r"(?!india\b)[a-z]", re.I), "work-authorisation restricted"),
    (re.compile(r"\b(?:us|u\.s\.|eu|uk) citizens? (?:only|required)\b|"
                r"\bcitizenship (?:is )?required\b|"
                r"\bsecurity clearance (?:is )?required\b|"
                r"\bactive (?:secret|ts/sci|top secret) clearance\b", re.I),
     "citizenship/clearance gated"),
    (re.compile(r"\b(on[- ]?site|hybrid)\b", re.I), "onsite/hybrid"),
]

_CURRENCY = {"$": "USD", "usd": "USD", "€": "EUR", "eur": "EUR",
             "£": "GBP", "gbp": "GBP", "₹": "INR", "inr": "INR", "rs": "INR"}
_RATE_RE = re.compile(
    r"(?P<cur>\$|€|£|₹|usd|eur|gbp|inr|rs\.?)\s*"
    r"(?P<lo>\d[\d,]*(?:\.\d+)?)\s*(?P<lok>k)?"
    r"(?:\s*[-–—/to]+\s*(?:\$|€|£|₹)?\s*(?P<hi>\d[\d,]*(?:\.\d+)?)\s*(?P<hik>k)?)?"
    r"\s*(?P<per>/\s*(?:hr|hour|mo|month|yr|year|week|wk)\b|"
    r"per\s+(?:hour|month|year|annum|week)\b|"
    r"(?:an?\s+)?(?:hourly|monthly|annual(?:ly)?|yearly)\b|"
    r"/\s*(?:hr|hour)\b)?",
    re.I)
_HOURS = {"hr": 1.0, "hour": 1.0, "hourly": 1.0, "week": 40.0, "wk": 40.0,
          "mo": 173.0, "month": 173.0, "monthly": 173.0,
          "yr": 2080.0, "year": 2080.0, "annum": 2080.0,
          "annual": 2080.0, "annually": 2080.0, "yearly": 2080.0}


def parse_rate(salary, desc=""):
    """Best-effort hourly rate from salary/desc text.

    Returns (per_hour_low_end, currency) or (None, None). A bare amount with
    no period ("$5,000 fixed price") is NOT guessed into an hourly rate, and
    non-USD rates are returned unconverted -- no invented FX rates.
    """
    for text in (str(salary or ""), str(desc or "")):
        for m in _RATE_RE.finditer(text):
            per = re.sub(r"[^a-z]", "", (m.group("per") or "").lower())
            per = per[3:] if per.startswith("per") else per
            lo = float(m.group("lo").replace(",", ""))
            if m.group("lok"):
                lo *= 1000
            if not per:
                # "$120k-$150k" with no period is an annual salary in every
                # feed this app reads; a small bare amount is a fixed price.
                if lo >= 30000:
                    per = "year"
                else:
                    continue
            if per not in _HOURS:
                continue
            cur = _CURRENCY.get(m.group("cur").lower().rstrip("."), "USD")
            return round(lo / _HOURS[per], 2), cur
    return None, None


def _field_hits(keywords, title, tags, desc):
    """(distinct keywords hit, best field factor) for one skill group."""
    hits, factor = set(), 0.0
    for kw in keywords:
        rx = r"(?<![a-z0-9])" + re.escape(kw)
        if re.search(rx, title):
            hits.add(kw); factor = max(factor, 1.0)
        elif re.search(rx, tags):
            hits.add(kw); factor = max(factor, 0.85)
        elif re.search(rx, desc):
            hits.add(kw); factor = max(factor, 0.55)
    return hits, factor


def score_job(job, profile=None):
    """Fit dict for one job dict {title,tags,desc,loc,salary,...}."""
    profile = profile or Profile()
    title = str(job.get("title") or "").lower()
    tags = " ".join(str(x) for x in (job.get("tags") or [])).lower()
    desc = str(job.get("desc") or "").lower()
    loc = str(job.get("loc") or "").lower()
    blob = " ".join([title, tags, desc, loc])

    # --- skills (<=55) ---
    skill_pts, matched = 0.0, []
    for label, cap, kws in _SKILLS:
        hits, factor = _field_hits(kws, title, tags, desc)
        if hits:
            breadth = min(0.25, 0.08 * (len(hits) - 1))
            skill_pts += cap * min(1.0, factor + breadth)
            matched.append(label)
    skill_pts = min(_SKILL_CAP, skill_pts)
    penalty = 0
    if _OFF_PROFILE_TITLE.search(title) and "offensive security" not in matched:
        penalty = 15

    # --- remote eligibility (<=20) ---
    eligible, blockers = True, []
    for rx, why in _INELIGIBLE:
        # Onsite/hybrid only counts from title/loc: descriptions of remote
        # gigs routinely mention a hybrid *client* team.
        hay = (title + " " + loc) if why == "onsite/hybrid" else blob
        if rx.search(hay):
            eligible, blockers = False, [why]
            break
    if not eligible:
        elig_pts, elig_why = 0, blockers[0]
    elif _ELIGIBLE.search(loc + " " + title) or _ELIGIBLE.search(desc):
        elig_pts, elig_why = 20, "remote, India-eligible"
    elif "remote" in blob:
        elig_pts, elig_why = 12, "remote (eligibility unstated)"
    else:
        elig_pts, elig_why = 6, "remote unstated"

    # --- rate vs floor (<=15) ---
    rate, currency = parse_rate(job.get("salary"), job.get("desc"))
    floor = float(profile.rate_floor_usd_hr or 0)
    below_floor = False
    if rate is None:
        rate_pts, rate_why = 5, "rate unstated"
    elif currency != "USD":
        rate_pts = 8
        rate_why = "%s %.0f/hr (not compared to USD floor)" % (currency, rate)
    elif not floor:
        rate_pts, rate_why = 10, "$%.0f/hr" % rate
    elif rate >= 1.5 * floor:
        rate_pts, rate_why = 15, "$%.0f/hr, well above floor" % rate
    elif rate >= floor:
        rate_pts, rate_why = 12, "$%.0f/hr, at/above floor" % rate
    elif rate >= 0.75 * floor:
        rate_pts, rate_why = 6, "$%.0f/hr, just under floor" % rate
        below_floor = True
    else:
        rate_pts, rate_why = 2, "$%.0f/hr, below floor" % rate
        below_floor = True

    # --- contract / timezone shape (<=10) ---
    shape_pts, shape_why = 3, ""
    if re.search(r"\b(contract|freelance|part[- ]time|consulting|gig)\b", blob):
        shape_pts, shape_why = 6, "contract/freelance"
    if re.search(r"\b(async|asynchronous|flexible hours|ist|india time|"
                 r"apac hours|overlap with india)\b", blob):
        shape_pts += 4
        shape_why = (shape_why + ", async/IST-friendly").strip(", ")
    shape_pts = min(10, shape_pts)

    score = skill_pts + elig_pts + rate_pts + shape_pts - penalty
    caps = []
    if not eligible:
        score, caps = min(score, INELIGIBLE_CAP), ["capped: " + blockers[0]]
    if below_floor:
        score = min(score, BELOW_FLOOR_CAP)
        caps.append("capped: below rate floor")
    score = int(round(max(0, min(100, score))))

    bits = []
    if matched:
        bits.append(" + ".join(matched[:3]))
    else:
        bits.append("no core-skill match")
    bits += [elig_why, rate_why]
    if shape_why:
        bits.append(shape_why)
    if penalty:
        bits.append("off-profile title")
    why = "%d/100: %s%s" % (score, "; ".join(bits),
                             (" [" + "; ".join(caps) + "]") if caps else "")
    return {"score": score, "why": why, "eligible": eligible,
            "below_floor": below_floor,
            "rate_per_hr": rate, "rate_currency": currency,
            "matched": matched,
            "breakdown": {"skills": round(skill_pts, 1),
                          "eligibility": elig_pts, "rate": rate_pts,
                          "shape": shape_pts, "penalty": -penalty}}


def annotate(jobs, profile=None):
    """Attach job['fit'] in place; returns the same list."""
    profile = profile or Profile.from_config()
    for j in jobs:
        j["fit"] = score_job(j, profile)
    return jobs


def rank_jobs(jobs, profile=None):
    """Annotated copy sorted best-fit first (newest breaks ties)."""
    annotate(jobs, profile)
    return sorted(jobs, key=lambda j: (j["fit"]["score"], j.get("date") or 0),
                  reverse=True)


def partition_alerts(jobs, profile=None):
    """(instant, digest): instant = eligible, not below floor, score >=
    threshold. Everything else waits for the daily digest/dashboard.
    Ranking/alerting only -- this never applies to anything."""
    profile = profile or Profile.from_config()
    ranked = rank_jobs(list(jobs), profile)
    instant = [j for j in ranked
               if j["fit"]["eligible"] and not j["fit"]["below_floor"]
               and j["fit"]["score"] >= profile.threshold]
    instant_ids = {id(j) for j in instant}
    digest = [j for j in ranked if id(j) not in instant_ids]
    return instant, digest
