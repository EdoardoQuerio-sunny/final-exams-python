from datetime import datetime, timedelta, timezone

import pytest

from fad_downloader.domain import FadError
from fad_downloader.scheduler import Scheduler


def test_due_jobs_run_once_and_repeat_only_on_success(tmp_path):
    scheduler = Scheduler(tmp_path)
    now = datetime.now(timezone.utc)
    once = scheduler.add(now.isoformat())
    repeat = scheduler.add(now.isoformat(), interval=60)
    future = scheduler.add((now + timedelta(hours=1)).isoformat())
    calls = []
    result = scheduler.run_due(lambda job: calls.append(job["id"]) or 0, now)
    assert {j["id"] for j in result} == {once["id"], repeat["id"]}
    assert future["id"] not in calls
    assert scheduler.run_due(lambda job: 0, now) == []
    assert len(scheduler.run_due(lambda job: 0, now + timedelta(seconds=60))) == 1


def test_blocked_and_crashed_jobs_are_not_blindly_retried(tmp_path):
    scheduler = Scheduler(tmp_path)
    now = datetime.now(timezone.utc)
    scheduler.add(now.isoformat(), interval=1)
    assert scheduler.run_due(lambda job: 4, now)[0]["state"] == "blocked"
    assert scheduler.run_due(lambda job: 0, now + timedelta(seconds=5)) == []
    job = scheduler.add(now.isoformat())
    with pytest.raises(RuntimeError):
        scheduler.run_due(lambda job: (_ for _ in ()).throw(RuntimeError("crash")), now)
    assert next(j for j in scheduler.jobs() if j["id"] == job["id"])["state"] == "running"
    assert scheduler.run_due(lambda job: 0, now) == []


def test_queue_lock_prevents_parallel_runners(tmp_path):
    scheduler = Scheduler(tmp_path)
    scheduler.add(datetime.now(timezone.utc).isoformat())

    def execute(job):
        with pytest.raises(FadError, match="Workspace"):
            Scheduler(tmp_path).run_due(lambda job: 0)
        return 0
    assert scheduler.run_due(execute)[0]["state"] == "done"


def test_cancel_timezone_and_validation(tmp_path):
    scheduler = Scheduler(tmp_path)
    with pytest.raises(FadError, match="fuso"):
        scheduler.add("2026-11-16T12:00:00")
    with pytest.raises(FadError):
        scheduler.add("2026-11-16T12:00:00Z", workers=100)
    job = scheduler.add("2026-11-16T12:00:00Z")
    scheduler.cancel(job["id"])
    assert scheduler.run_due(lambda job: 0) == []
