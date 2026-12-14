"""Check exclusion and lock release across separate processes."""
import subprocess
import sys

import pytest

import digest
from conftest import job


def test_other_writer_exits_before_fetch_and_abrupt_exit_releases_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(digest, "__file__", str(tmp_path / "digest.py"))
    calls = []
    monkeypatch.setattr(digest, "SOURCES", [("A", lambda: calls.append("A") or [job(1)], 0)])
    code = """
import sys, digest
digest.__file__ = sys.argv[1]
def wait():
    print("holding", flush=True)
    sys.stdin.readline()
    return []
digest.SOURCES = [("A", wait, 0)]
digest.main()
"""
    with subprocess.Popen(
        [sys.executable, "-c", code, digest.__file__],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as process:
        try:
            assert process.stdout.readline().strip() == "holding"
            with pytest.raises(SystemExit, match="already running"):
                digest.main()
            assert calls == []
        finally:
            process.kill()
            process.wait(timeout=10)

    digest.main()
    assert calls == ["A"]
    assert len(list((tmp_path / "digests").glob("*.md"))) == 1


def test_failure_releases_lock_for_next_run(tmp_path, monkeypatch):
    monkeypatch.setattr(digest, "__file__", str(tmp_path / "digest.py"))
    monkeypatch.setattr(digest, "SOURCES", [])
    with pytest.raises(SystemExit, match="Every feed failed"):
        digest.main()
    monkeypatch.setattr(digest, "SOURCES", [("A", lambda: [job(2)], 0)])
    digest.main()
    complete, = (tmp_path / "digests").glob("*.md")
    assert "Python developer 2" in complete.read_text(encoding="utf-8")
