"""Background jobs (generate, export) run one at a time on a worker thread."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from ..client import AuthError, UnreachableError

log = logging.getLogger("immichcal.jobs")


def friendly_error(e):
    if isinstance(e, AuthError):
        return "Immich rejected the API key. Check it in Settings (it may be wrong or revoked)."
    if isinstance(e, UnreachableError):
        return f"{e} — check the Immich URL in Settings and that the server is running."
    return str(e) or e.__class__.__name__


class Job:
    def __init__(self, kind, year):
        self.id = uuid.uuid4().hex
        self.kind = kind
        self.year = year
        self.status = "queued"   # queued | running | done | error
        self.message = "Waiting to start…"
        self.done = 0
        self.total = 0
        self.error = None
        self.result = None
        self.created = time.time()
        self.finished = None
        self.history = []  # distinct progress messages, oldest first

    def update(self, message=None, done=None, total=None):
        if message is not None:
            self.message = message
            if not self.history or self.history[-1] != message:
                self.history = (self.history + [message])[-300:]
        if done is not None:
            self.done = done
        if total is not None:
            self.total = total

    def to_dict(self):
        return {"id": self.id, "kind": self.kind, "year": self.year, "status": self.status,
                "message": self.message, "done": self.done, "total": self.total,
                "error": self.error, "result": self.result}


class JobManager:
    def __init__(self, keep=50):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job")
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.keep = keep

    def active_for(self, year):
        with self.lock:
            return next((j for j in self.jobs.values()
                         if j.year == year and j.status in ("queued", "running")), None)

    def submit(self, kind, year, fn):
        """Start fn(job). If a job is already queued/running for that year, return it instead."""
        with self.lock:
            busy = next((j for j in self.jobs.values()
                         if j.year == year and j.status in ("queued", "running")), None)
            if busy:
                return busy, False
            job = Job(kind, year)
            self.jobs[job.id] = job
            self._trim()
        self.pool.submit(self._run, job, fn)
        return job, True

    def _run(self, job, fn):
        job.status = "running"
        try:
            job.result = fn(job)
            job.status = "done"
            job.message = "Finished"
        except Exception as e:  # noqa: BLE001 - report every failure to the UI
            job.status = "error"
            job.error = friendly_error(e)
            job.message = "Failed"
            if not isinstance(e, (AuthError, UnreachableError, ValueError)):
                log.exception("Job %s (%s %s) failed", job.id, job.kind, job.year)
        finally:
            job.finished = time.time()

    def get(self, job_id):
        return self.jobs.get(job_id)

    def _trim(self):
        done = sorted((j for j in self.jobs.values() if j.finished), key=lambda j: j.finished)
        for j in done[: max(0, len(self.jobs) - self.keep)]:
            self.jobs.pop(j.id, None)

    def wait(self, job_id, timeout=60):
        """Block until a job finishes (used by tests)."""
        end = time.time() + timeout
        while time.time() < end:
            j = self.jobs[job_id]
            if j.status in ("done", "error"):
                return j
            time.sleep(0.05)
        raise TimeoutError(job_id)
