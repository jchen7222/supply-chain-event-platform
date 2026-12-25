"""One source being down must not cost the other sources their day.

openFDA, IMF and the NY Fed keep no history, so a snapshot that is not
committed today cannot be collected tomorrow. On 2026-10-24 (openFDA HTTP 500)
and 2026-12-22 (IMF connection refused) one failed step skipped every later
step, including the commit. These tests pin the wiring that prevents it."""
import json
import os

import pytest
import yaml

from ingest.envelope import EventLog

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def job():
    with open(os.path.join(ROOT, ".github", "workflows", "ingest.yml")) as f:
        return yaml.safe_load(f)["jobs"]["snapshot"]


def _snapshots(job):
    return [s for s in job["steps"] if "ingest.run_snapshot" in s.get("run", "")]


def test_every_source_and_the_commit_run_after_another_source_fails(job):
    commit = [s for s in job["steps"] if "git commit" in s.get("run", "")]
    assert len(_snapshots(job)) == 4 and len(commit) == 1
    for step in _snapshots(job) + commit:
        cond = str(step.get("if", ""))
        assert "!cancelled()" in cond, step["name"]
        assert "steps.deps.outcome == 'success'" in cond, step["name"]


def test_a_failed_source_still_turns_the_run_red(job):
    assert not job.get("continue-on-error")
    for step in job["steps"]:
        assert not step.get("continue-on-error"), step.get("name")


def test_hung_sources_cannot_use_up_the_time_the_commit_needs(job):
    budget = sum(s["timeout-minutes"] for s in _snapshots(job))
    assert budget + 5 <= job["timeout-minutes"]


def test_an_interrupted_write_leaves_the_collected_history_intact(tmp_path, monkeypatch):
    """The commit now runs after failures too, so a half-written event log
    must never be left where `git add data/` would pick it up."""
    path = tmp_path / "event_log.jsonl"
    log = EventLog()
    for i in range(3):
        log.append("t", "s", f"e{i}", {"v": i}, "2026-01-01", "2026-01-01")
    log.to_jsonl(str(path))
    before = path.read_bytes()

    real, calls = json.dumps, []
    def dies_on_second(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(*a, **k)
    monkeypatch.setattr("ingest.envelope.json.dumps", dies_on_second)
    with pytest.raises(KeyboardInterrupt):
        log.to_jsonl(str(path))
    assert path.read_bytes() == before
