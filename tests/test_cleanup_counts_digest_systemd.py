"""Cleanup guards: README counts match code, digest is public-feeds-only,
and the systemd unit is a template the installer renders per user/path."""
import os
import re
import shutil
import subprocess

import pytest

import digest
import sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_feed_counts_are_nine_total_six_public_three_authenticated():
    assert len(sources.SOURCES) == 9
    assert len(sources.PUBLIC_SOURCES) == 6
    assert len(sources.AUTH_SOURCES) == 3
    assert sources.SOURCES == sources.PUBLIC_SOURCES + sources.AUTH_SOURCES
    assert {n for n, _, _ in sources.AUTH_SOURCES} == {
        "Reddit r/forhire", "Freelancer.com", "Upwork"}


def test_digest_only_iterates_public_feeds():
    # digest.SOURCES is the table collect() walks; it must never contain an
    # authenticated feed, even when tokens exist in .env.
    assert digest.SOURCES == sources.PUBLIC_SOURCES
    names = {n for n, _, _ in digest.SOURCES}
    assert not names & {"Reddit r/forhire", "Freelancer.com", "Upwork"}


def test_readme_counts_match_code():
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    dashboard = open(os.path.join(ROOT, "dashboard.html"), encoding="utf-8").read()
    portals = len(re.findall(r"\{c:'", dashboard.split("const PLATFORMS=[")[1]
                             .split("\n];")[0]))
    assert portals == 40
    assert "9 job feeds" in readme and "a dozen" not in readme
    assert "40 freelance/gig portals" in readme
    assert "40-portal directory" in readme
    assert "40+" not in readme


def test_systemd_unit_is_a_template_without_hardcoded_user():
    unit = open(os.path.join(ROOT, "gig-radar.service"), encoding="utf-8").read()
    assert "hakuza" not in unit and "/home/" not in unit
    assert "User=__GIG_RADAR_USER__" in unit
    assert "WorkingDirectory=__GIG_RADAR_DIR__" in unit
    assert 'ExecStart="__GIG_RADAR_DIR__/venv/bin/python" server.py' in unit


@pytest.mark.skipif(shutil.which("bash") is None, reason="installer is bash")
def test_installer_print_renders_user_and_path():
    env = dict(os.environ, GIG_RADAR_USER="alice",
               GIG_RADAR_DIR="/srv/my gig-radar")
    out = subprocess.run(["bash", os.path.join(ROOT, "install-service.sh"),
                          "--print"], capture_output=True, text=True,
                         env=env, timeout=30)
    assert out.returncode == 0, out.stderr
    assert "User=alice" in out.stdout
    assert "WorkingDirectory=/srv/my gig-radar" in out.stdout
    assert "__GIG_RADAR_" not in out.stdout and "hakuza" not in out.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="installer is bash")
def test_installer_refuses_root_service_user():
    env = dict(os.environ, GIG_RADAR_USER="root")
    out = subprocess.run(["bash", os.path.join(ROOT, "install-service.sh"),
                          "--print"], capture_output=True, text=True,
                         env=env, timeout=30)
    assert out.returncode != 0
    assert "root" in out.stderr
