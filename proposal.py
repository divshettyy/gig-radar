"""Proposal drafts from resume facts only -- never auto-apply, never auto-send.

Pure stdlib, no network, no side effects. ``draft_proposal`` returns text for
Vin to review, edit and paste himself on the source site. Anything the facts
do not state (rate, timeline, start date) stays as a [bracketed placeholder]
instead of being invented. Facts come from ``profile.local.json`` when present
(copy ``profile.example.json`` and edit), else the example file, whose source
is reported to the caller so it is never mistaken for a personal profile.
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_PROFILE = os.path.join(HERE, "profile.local.json")
EXAMPLE_PROFILE = os.path.join(HERE, "profile.example.json")

# Skill label -> words in a gig that make that skill relevant. Only skills
# listed in the facts AND matched here are claimed in a draft.
_SKILL_WORDS = {
    "offensive security": ["pentest", "penetration", "offensive", "red team",
                           "vulnerability", "bug bounty", "ethical hack"],
    "web/api security": ["web", "api", "owasp", "burp", "graphql"],
    "mobile security": ["mobile", "android", "ios", "masvs", "frida"],
    "ai security": ["ai security", "llm", "prompt injection", "genai",
                    "ml security"],
    "python automation": ["python", "automation", "scripting"],
}

_PLACEHOLDERS = ("[your rate]", "[your timeline]", "[your start date]")


def load_facts(path=None):
    """(facts dict, source label). Explicit path > profile.local.json > example."""
    candidates = [path] if path else [LOCAL_PROFILE, EXAMPLE_PROFILE]
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            with open(candidate, encoding="utf-8") as fh:
                facts = json.load(fh)
            source = ("profile.local.json" if candidate == LOCAL_PROFILE
                      else os.path.basename(candidate))
            return facts, source
    return {}, "none"


def matched_skills(job, facts):
    """Fact-listed skills the gig actually asks for (order = facts order)."""
    blob = " ".join([str(job.get("title") or ""),
                     " ".join(str(t) for t in job.get("tags") or []),
                     str(job.get("desc") or "")]).lower()
    out = []
    for skill in facts.get("skills") or []:
        words = _SKILL_WORDS.get(str(skill).lower(), [str(skill).lower()])
        if any(re.search(r"(?<![a-z0-9])" + re.escape(w), blob) for w in words):
            out.append(skill)
    return out


def draft_proposal(job, facts):
    """Tailored draft text. Claims only what ``facts`` states; unknowns stay
    as placeholders for Vin to fill before he sends anything himself."""
    title = str(job.get("title") or "this role").strip()
    company = str(job.get("company") or "").strip()
    skills = matched_skills(job, facts)
    lines = ["Hi%s," % ((" " + company + " team") if company else ""), ""]
    role = facts.get("role") or "[your role]"
    lines.append("I am applying for %s. I am an %s%s." % (
        title, role,
        (" with " + facts["experience"]) if facts.get("experience") else ""))
    if skills:
        lines.append("Relevant to this gig: %s." % ", ".join(skills))
    elif facts.get("skills"):
        lines.append("My background: %s." % ", ".join(facts["skills"]))
    if facts.get("employers"):
        lines.append("Recent roles: %s." % "; ".join(facts["employers"]))
    if facts.get("certifications"):
        lines.append("Certifications: %s." % ", ".join(facts["certifications"]))
    if facts.get("in_progress"):
        lines.append("Currently in progress (not yet held): %s."
                     % ", ".join(facts["in_progress"]))
    if facts.get("availability"):
        lines.append("Availability: %s." % facts["availability"])
    if facts.get("location"):
        lines.append("Location: %s." % facts["location"])
    lines += ["",
              "Rate: %s. Timeline: %s. Earliest start: %s."
              % _PLACEHOLDERS,
              "Happy to share my resume and discuss scope before starting.",
              "",
              "Thanks for considering,",
              facts.get("name") or "[your name]"]
    return "\n".join(lines)


def followup_draft(job, facts, days_since_applied=None):
    """Follow-up text draft only -- sending it is always Vin's manual step."""
    title = str(job.get("title") or "the role").strip()
    when = (" %d days ago" % days_since_applied) if days_since_applied else ""
    return ("Hi,\n\nFollowing up on my application for %s, sent%s. "
            "I remain available and happy to discuss scope, timeline or "
            "rate. Thanks for your time.\n\n%s"
            % (title, when, facts.get("name") or "[your name]"))


def saved_answers(facts):
    """Reusable answers library from the facts file ({} when unset)."""
    answers = facts.get("answers") or {}
    return {str(k): str(v) for k, v in answers.items()}
