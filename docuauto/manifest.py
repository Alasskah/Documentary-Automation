"""The job record (job.json): what ran, with what, at what cost, and what happened.

It is saved after every step (atomically), so even a crashed run leaves an
accurate record. It also carries the upload status, which in Phase 1 is
always "not_attempted" because no upload code exists yet. Later phases will
use the same record to avoid publishing duplicates.
"""

from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Union


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobManifest:
    def __init__(
        self,
        job_dir: Union[str, Path],
        job_id: str,
        kind: str = "phase1-sample",
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.path = Path(job_dir) / "job.json"
        self.logger = logger
        self.data: Dict[str, Any] = {
            "job_id": job_id,
            "kind": kind,
            "status": "running",
            "created_at": _now(),
            "finished_at": None,
            "steps": [],
            "tools": {},
            "assets": [],
            "outputs": {},
            "costs": {
                "paid_api_calls": 0,
                "estimated_cost_usd": 0.0,
                "note": "Phase 1 uses no paid services.",
            },
            "upload": {
                "status": "not_attempted",
                "note": "Phase 1 contains no upload code. Nothing was published.",
            },
            "errors": [],
        }

    # -- recording -----------------------------------------------------
    def set_tool(self, name: str, value: str) -> None:
        self.data["tools"][name] = value
        self.save()

    def add_asset(self, **fields: Any) -> None:
        self.data["assets"].append(fields)
        self.save()

    def set_output(self, name: str, value: Any) -> None:
        self.data["outputs"][name] = value
        self.save()

    def record_error(self, exc: BaseException) -> None:
        self.data["errors"].append({"time": _now(), "type": type(exc).__name__, "message": str(exc)})

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        """Time a step; record success or failure; re-raise any error."""
        entry: Dict[str, Any] = {"name": name, "status": "running", "started_at": _now()}
        self.data["steps"].append(entry)
        started = time.monotonic()
        if self.logger:
            self.logger.info("Step: %s", name)
        try:
            yield
        except BaseException as exc:
            entry.update(status="failed", seconds=round(time.monotonic() - started, 2))
            self.record_error(exc)
            self.data["status"] = "failed"
            self.data["finished_at"] = _now()
            self.save()
            raise
        entry.update(status="ok", seconds=round(time.monotonic() - started, 2))
        self.save()

    def finish(self, status: str) -> None:
        self.data["status"] = status
        self.data["finished_at"] = _now()
        self.save()

    # -- saving / loading ---------------------------------------------
    def save(self) -> None:
        """Write atomically: a half-written file can never replace a good one."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def load(path: Union[str, Path]) -> Dict[str, Any]:
        return json.loads(Path(path).read_text(encoding="utf-8"))
