"""Fit scoring: Vin's skills, rate floor, remote eligibility, threshold
alerts. Pure/synthetic -- no network, no applying to anything, ever."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fit  # noqa: E402

P = fit.Profile(rate_floor_usd_hr=40, threshold=70)


def job(**over):
    j = {"id": "x", "title": "", "company": "Acme", "url": "https://e.example/1",
         "date": 1, "tags": [], "salary": None, "loc": "Remote", "desc": "",
         "src": "RemoteOK"}
    j.update(over)
    return j


STRONG = job(title="Senior Penetration Tester - Web/API",
             tags=["pentest", "owasp"], loc="Remote, worldwide",
             salary="$80/hr",
             desc="Contract, async. API security testing with Burp Suite. "
                  "Python automation.")


class ScoreTests(unittest.TestCase):
    def test_strong_match_scores_high_with_why_line(self):
        f = fit.score_job(STRONG, P)
        self.assertGreaterEqual(f["score"], 85)
        self.assertTrue(f["eligible"])
        self.assertFalse(f["below_floor"])
        self.assertIn("offensive security", f["why"])
        self.assertIn("India-eligible", f["why"])
        self.assertTrue(f["why"].startswith("%d/100:" % f["score"]))

    def test_each_core_skill_family_matches(self):
        # Python alone is a supporting skill, so it honestly scores lower
        # than the security families; it must still match and rank mid-pack.
        for title, floor in (
                ("Mobile Security Engineer - Android penetration testing", 55),
                ("AI Security Researcher - LLM security", 55),
                ("API Security Consultant", 55),
                ("Python automation for security tooling", 45)):
            f = fit.score_job(job(title=title, loc="Worldwide",
                                  salary="$70/hr", desc="contract"), P)
            self.assertTrue(f["matched"], title)
            self.assertGreaterEqual(f["score"], floor, title)

    def test_unrelated_gig_scores_low(self):
        f = fit.score_job(job(title="Blog writer", desc="content writing"), P)
        self.assertLess(f["score"], 40)
        self.assertIn("no core-skill match", f["why"])

    def test_score_always_within_0_100(self):
        for j in (STRONG, job(), job(title="x" * 500, desc="pentest " * 200)):
            self.assertTrue(0 <= fit.score_job(j, P)["score"] <= 100)


class EligibilityTests(unittest.TestCase):
    def test_region_locked_caps_score_despite_skills_and_rate(self):
        f = fit.score_job(job(title="Penetration Tester", loc="Remote - US",
                              salary="$100/hr", desc="US only"), P)
        self.assertFalse(f["eligible"])
        self.assertLessEqual(f["score"], fit.INELIGIBLE_CAP)

    def test_citizenship_and_clearance_gate(self):
        for desc in ("US citizens only", "Active TS/SCI clearance required",
                     "Must be based in Germany",
                     "Authorized to work in the United States"):
            f = fit.score_job(job(title="Pentester", desc=desc,
                                  loc="Remote"), P)
            self.assertFalse(f["eligible"], desc)

    def test_india_and_worldwide_are_eligible(self):
        for loc in ("Remote - India", "Worldwide", "Remote, APAC",
                    "Work from anywhere"):
            f = fit.score_job(job(title="Pentester", loc=loc), P)
            self.assertTrue(f["eligible"], loc)
            self.assertEqual(f["breakdown"]["eligibility"], 20, loc)

    def test_us_team_mention_does_not_lock_out(self):
        f = fit.score_job(job(title="Pentester", loc="Remote worldwide",
                              desc="You will work with our US team, async."), P)
        self.assertTrue(f["eligible"])


class RateTests(unittest.TestCase):
    def test_below_floor_caps_and_blocks_instant(self):
        f = fit.score_job(job(title="Penetration Tester", loc="Worldwide",
                              salary="$10/hr", desc="contract"), P)
        self.assertTrue(f["below_floor"])
        self.assertLessEqual(f["score"], fit.BELOW_FLOOR_CAP)

    def test_no_floor_set_means_no_below_floor_judgement(self):
        f = fit.score_job(job(title="Pentester", salary="$10/hr"),
                          fit.Profile(rate_floor_usd_hr=0))
        self.assertFalse(f["below_floor"])

    def test_parse_rate_formats(self):
        self.assertEqual(fit.parse_rate("$80/hr"), (80.0, "USD"))
        self.assertEqual(fit.parse_rate("$60-$90 per hour"), (60.0, "USD"))
        self.assertEqual(fit.parse_rate("$120k-$150k"),
                         (round(120000 / 2080, 2), "USD"))
        self.assertEqual(fit.parse_rate(None, "pay is $45 per hour"),
                         (45.0, "USD"))
        self.assertEqual(fit.parse_rate("₹2,000/hr"), (2000.0, "INR"))

    def test_fixed_price_is_not_guessed_hourly(self):
        self.assertEqual(fit.parse_rate("$5,000 fixed price"), (None, None))
        self.assertEqual(fit.parse_rate(None, ""), (None, None))


class ThresholdTests(unittest.TestCase):
    def test_partition_instant_vs_digest(self):
        weak = job(id="w", title="Blog writer")
        locked = job(id="l", title="Penetration Tester", loc="Remote - US",
                     salary="$100/hr", desc="US only")
        instant, digest = fit.partition_alerts(
            [weak, dict(STRONG, id="s"), locked], P)
        self.assertEqual([j["id"] for j in instant], ["s"])
        self.assertEqual({j["id"] for j in digest}, {"w", "l"})
        self.assertIn("fit", instant[0])  # annotated for notify/dashboard

    def test_rank_is_best_fit_first(self):
        ranked = fit.rank_jobs([job(id="a", title="Blog writer"),
                                dict(STRONG, id="b")], P)
        self.assertEqual([j["id"] for j in ranked], ["b", "a"])

    def test_no_auto_apply_surface(self):
        # Scoring ranks/alerts only; there must be no apply/send entry point.
        for name in ("apply", "auto_apply", "send_proposal", "submit"):
            self.assertFalse(hasattr(fit, name), name)


if __name__ == "__main__":
    unittest.main()
