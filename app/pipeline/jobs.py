"""Runs syncs in the background, one at a time."""

import logging
import threading
import uuid
from datetime import datetime, timezone

from ..connectors.base import ConnectorError
from ..embedding.embedder import ModelError

log = logging.getLogger("ai-project.sync")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Busy(Exception):
    """Another sync is running."""


class SyncJobs:
    def __init__(self, run_sync, save=lambda job: None):
        self._save = save  # keeps the numbers of the last sync over a restart
        self._run_sync = run_sync
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._current: threading.Thread | None = None
        self._latest = ""

    def start(self, run=None) -> dict:
        """Starts a sync, or returns the one that is already running.

        `run` replaces the normal sync. It can't be answered with a different running one.
        """
        with self._lock:
            if self._latest and self._jobs[self._latest]["status"] == "running":
                if run:
                    raise Busy("Another sync is running. Try again when it has finished.")
                return self._jobs[self._latest]
            job = {"job_id": uuid.uuid4().hex[:12], "status": "running", "started_at": now(),
                   "finished_at": None, "result": None, "error": None, "progress": {}}  # fmt: skip
            self._jobs[job["job_id"]] = job
            self._latest = job["job_id"]
            while len(self._jobs) > 50:
                self._jobs.pop(next(iter(self._jobs)))
            self._current = threading.Thread(target=self._run, args=(job, run or self._run_sync), daemon=True)
            self._current.start()
            return job

    def _run(self, job, run):
        try:
            done = {"status": "completed", "result": run(job["progress"])}
        except (ConnectorError, ModelError) as e:
            done = {"status": "failed", "error": str(e)}
        except Exception:
            log.exception("Sync failed")
            done = {"status": "failed", "error": "Unexpected error, see the server log"}
        job.update(done, finished_at=now())
        self._save(job)

    def get(self, job_id: str) -> dict | None:
        return self._jobs.get(job_id)

    def latest(self) -> dict | None:
        return self._jobs.get(self._latest)

    def wait(self):
        if self._current:
            self._current.join()
