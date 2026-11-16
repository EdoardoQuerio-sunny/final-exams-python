"""Coda portabile: job dichiarativi, scadenze UTC, niente comandi shell."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
# Processo Python scelto dall'app, argv senza shell.
import subprocess  # nosec B404
import re
import sys
from threading import Event
import uuid

from .domain import FadError
from .storage import SafeRoot


def utc(value):
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is None:
            raise ValueError
        return date.astimezone(timezone.utc)
    except (ValueError, AttributeError):
        raise FadError("CONFIG", "Usare una data ISO con fuso, ad esempio 2026-11-20T18:00:00+01:00.") from None


class Scheduler:
    def __init__(self, workspace):
        self.root = SafeRoot(Path(workspace), create=True)

    def jobs(self):
        data = self.root.json(".fad/schedule.json", {"version": 1, "jobs": []})
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("jobs"), list):
            raise FadError("STATE", "Coda pianificata non valida.")
        try:
            for job in data["jobs"]:
                if (not re.fullmatch(r"[0-9a-f]{32}", job["id"]) or
                        type(job["interval"]) is not int or job["interval"] < 0 or
                        type(job["workers"]) is not int or not 1 <= job["workers"] <= 8 or
                        not isinstance(job["courses"], list) or
                        any(type(c) is not int or c <= 0 for c in job["courses"]) or
                        type(job["enabled"]) is not bool or type(job["demo"]) is not bool or
                        job["state"] not in {"pending", "running", "done", "failed", "blocked"}):
                    raise ValueError
                utc(job["due"])
        except (KeyError, TypeError, ValueError):
            raise FadError("STATE", "Job pianificato corrotto.") from None
        return data["jobs"]

    def add(self, when, *, interval=0, courses=(), workers=1, demo=False):
        due = utc(when)
        if type(interval) is not int or interval < 0 or type(workers) is not int or not 1 <= workers <= 8:
            raise FadError("CONFIG", "Intervallo o parallelismo non valido.")
        if any(type(c) is not int or c <= 0 for c in courses):
            raise FadError("CONFIG", "ID corso non valido.")
        with self.root.lock():
            jobs = self.jobs()
            job = {"id": uuid.uuid4().hex, "due": due.isoformat(), "interval": interval,
                   "courses": list(courses), "workers": workers, "demo": bool(demo),
                   "enabled": True, "state": "pending"}
            jobs.append(job)
            self.root.write_json(".fad/schedule.json", {"version": 1, "jobs": jobs})
            return job

    def cancel(self, job_id):
        with self.root.lock():
            jobs = self.jobs()
            selected = next((j for j in jobs if j["id"] == job_id), None)
            if selected is None:
                raise FadError("CONFIG", "Job non trovato.")
            selected["enabled"] = False
            self.root.write_json(".fad/schedule.json", {"version": 1, "jobs": jobs})

    def run_due(self, execute, now=None):
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            raise FadError("CONFIG", "Il runner richiede un orario con fuso.")
        outcomes = []
        # Lock distinto da quello workspace, mantenuto durante il job. Un crash libera
        # il lock OS; il record running rimane incerto, senza retry automatico.
        queue_root = SafeRoot(self.root.root / ".fad/scheduler", create=True)
        with queue_root.lock():
            for candidate in self.jobs():
                if not candidate["enabled"] or candidate["state"] == "running" or utc(candidate["due"]) > now:
                    continue
                with self.root.lock():
                    jobs = self.jobs()
                    job = next(j for j in jobs if j["id"] == candidate["id"])
                    if not job["enabled"] or job["state"] == "running":
                        continue
                    job["state"] = "running"
                    self.root.write_json(".fad/schedule.json", {"version": 1, "jobs": jobs})
                try:
                    code = execute(dict(job))
                    if type(code) is not int:
                        raise FadError("STATE", "Esito job non valido.")
                    state = "done" if code == 0 else "blocked" if code == 4 else "failed"
                except (FadError, OSError):
                    state, code = "failed", 1
                with self.root.lock():
                    jobs = self.jobs()
                    current = next(j for j in jobs if j["id"] == job["id"])
                    current.update(state=state, exit_code=code, last_run=now.isoformat())
                    if current["interval"] and state == "done" and current["enabled"]:
                        current["due"] = (now + timedelta(seconds=current["interval"])).isoformat()
                        current["state"] = "pending"
                    else:
                        current["enabled"] = False
                    self.root.write_json(".fad/schedule.json", {"version": 1, "jobs": jobs})
                outcomes.append({"id": job["id"], "state": state, "exit_code": code})
        return outcomes

    def run_process(self, job, *, database=None, db_user=None, env_file=None):
        args = [sys.executable, "-m", "fad_downloader", "--no-log"]
        for flag, value in (("--database", database), ("--db-user", db_user), ("--env-file", env_file)):
            if value:
                args.extend([flag, str(value)])
        args.extend(["download", "--workspace", str(self.root.root), "--non-interactive",
                     "--workers", str(job["workers"]), "--resume-files", "--keep-versions"])
        if job["demo"]:
            args.append("--demo")
        for course in job["courses"]:
            args.extend(["--course-id", str(course)])
        # No shell, no password in argv, no prompt invisibile. L'autenticazione DB
        # viene fornita mediante ambiente dedicato ereditato, mai nel file del job.
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,  # nosec B603
                              stderr=subprocess.DEVNULL) as process:
            return process.wait()

    def serve(self, execute, cancel=None, poll_seconds=10):
        cancel = cancel or Event()
        while not cancel.is_set():
            self.run_due(execute)
            cancel.wait(poll_seconds)
