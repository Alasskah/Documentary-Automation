"""A documentary job: its stages, your approval gates, and its saved state.

Order is enforced. Expensive-or-irreversible stages cannot start until you
have approved the step before them:

  research -> script -> fact_check -> [GATE script_review]
  -> scene_plan -> [GATE plan_review]
  -> narration -> visuals -> sound -> preview -> [GATE preview_review]
  -> final_render

Re-running an earlier stage cancels later results and any approvals that
depended on them, so you never approve one thing and get another.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from ..errors import ConfigError, GateError
from ..ledger import CostLedger
from ..manifest import JobManifest

STAGES: List[str] = [
    "research", "script", "fact_check", "scene_plan", "narration",
    "visuals", "sound", "preview", "final_render",
]
# gate name -> (stage that must be done first, stage that stays locked until approved)
GATES: Dict[str, tuple] = {
    "script_review": ("fact_check", "scene_plan"),
    "plan_review": ("scene_plan", "narration"),
    "preview_review": ("preview", "final_render"),
}
STYLES = ("history", "mystery", "true-story", "nature")
MIN_MINUTES, MAX_MINUTES = 1, 20


INPUTS_HELP = """Optional: add your own source text here, one .txt or .md file per source.
Use PUBLIC material you are allowed to use. NOTE: on the free Gemini tier, text sent to Google may be
used to improve its products and read by human reviewers, so never add private or sensitive text.

File format:
TITLE: Name of the source
URL: https://where-you-found-it.example

...the text itself (at least 200 characters)...
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(text: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:limit].strip("-") or "topic"


class PipelineJob:
    def __init__(self, job_dir: Union[str, Path], manifest: JobManifest) -> None:
        self.dir = Path(job_dir)
        self.manifest = manifest
        self.ledger = CostLedger(manifest.data.get("ledger", {}).get("entries"))

    # -- creating and loading -------------------------------------------
    @classmethod
    def create(
        cls, jobs_dir: Union[str, Path], topic: str, style: str = "history",
        target_minutes: int = 10, now: Optional[datetime] = None,
    ) -> "PipelineJob":
        topic = " ".join(topic.split())
        if not topic or len(topic) > 200:
            raise ConfigError("The topic must be between 1 and 200 characters.")
        if style not in STYLES:
            raise ConfigError(f"Style must be one of: {', '.join(STYLES)}. You gave {style!r}.")
        if not MIN_MINUTES <= target_minutes <= MAX_MINUTES:
            raise ConfigError(f"Length must be {MIN_MINUTES}-{MAX_MINUTES} minutes (you gave {target_minutes}).")
        stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%d-%H%M%S")
        base = f"{slugify(topic)}-{stamp}"
        job_dir, n = Path(jobs_dir).resolve() / base, 1
        while job_dir.exists():
            n += 1
            job_dir = Path(jobs_dir).resolve() / f"{base}-{n}"
        job_dir.mkdir(parents=True)
        inputs = job_dir / "inputs"
        inputs.mkdir()
        (inputs / "README.txt").write_text(INPUTS_HELP, encoding="utf-8")
        manifest = JobManifest(job_dir, job_dir.name, kind="documentary")
        manifest.data["request"] = {"topic": topic, "style": style, "target_minutes": target_minutes}
        manifest.data["budget_mode"] = "free_only"
        manifest.data["pipeline"] = {
            "stages": {s: {"status": "pending"} for s in STAGES},
            "gates": {g: {"approved": False} for g in GATES},
        }
        manifest.data["ledger"] = {"entries": [], "total_cost_usd": 0.0}
        job = cls(job_dir, manifest)
        job.save()
        return job

    @classmethod
    def load(cls, job_dir: Union[str, Path]) -> "PipelineJob":
        path = Path(job_dir) / "job.json"
        if not path.is_file():
            raise ConfigError(f"No job found at {job_dir} (missing job.json).")
        data = JobManifest.load(path)
        if "pipeline" not in data:
            raise ConfigError(f"{job_dir} is not a documentary job (it may be a Phase 1 sample).")
        manifest = JobManifest(Path(job_dir), data["job_id"], kind=data.get("kind", "documentary"))
        manifest.data = data
        return cls(job_dir, manifest)

    # -- state ------------------------------------------------------------
    @property
    def _stages(self) -> Dict[str, Dict[str, Any]]:
        return self.manifest.data["pipeline"]["stages"]

    @property
    def _gates(self) -> Dict[str, Dict[str, Any]]:
        return self.manifest.data["pipeline"]["gates"]

    def stage_status(self, stage: str) -> str:
        self._check_stage(stage)
        return self._stages[stage]["status"]

    def gate_approved(self, gate: str) -> bool:
        if gate not in GATES:
            raise GateError(f"Unknown gate {gate!r}. Gates: {', '.join(GATES)}.")
        return bool(self._gates[gate]["approved"])

    @staticmethod
    def _check_stage(stage: str) -> None:
        if stage not in STAGES:
            raise GateError(f"Unknown stage {stage!r}. Stages: {', '.join(STAGES)}.")

    def save(self) -> None:
        self.manifest.data["ledger"] = {
            "entries": self.ledger.entries, "total_cost_usd": self.ledger.total_cost_usd,
        }
        costs = self.manifest.data["costs"]
        costs["estimated_cost_usd"] = self.ledger.total_cost_usd
        costs["paid_api_calls"] = 0
        costs["note"] = "Free-only mode: paid providers are blocked."
        self.manifest.save()

    # -- moving through the pipeline ---------------------------------------
    def start(self, stage: str) -> None:
        self._check_stage(stage)
        index = STAGES.index(stage)
        for earlier in STAGES[:index]:
            if self._stages[earlier]["status"] != "done":
                raise GateError(f"Cannot start '{stage}': '{earlier}' is not finished "
                                f"(it is {self._stages[earlier]['status']}).")
        for gate, (_, locked) in GATES.items():
            if locked == stage and not self._gates[gate]["approved"]:
                raise GateError(f"Cannot start '{stage}' until you approve '{gate}'. "
                                f"Run: python -m docuauto approve <job> {gate}")
        if self._stages[stage]["status"] == "running":
            raise GateError(f"'{stage}' is already running.")
        # Re-running a stage invalidates everything after it, and approvals that depended on it.
        for later in STAGES[index + 1:]:
            self._stages[later] = {"status": "pending"}
        for gate, (after, _) in GATES.items():
            if STAGES.index(after) >= index:
                self._gates[gate] = {"approved": False}
        self._stages[stage] = {"status": "running", "started_at": _now()}
        if self.manifest.data.get("status") in ("blocked", "failed"):
            self.manifest.data["status"] = "running"   # resumed after a pause
        self.save()

    def complete(self, stage: str) -> None:
        self._require_running(stage)
        self._stages[stage].update(status="done", finished_at=_now())
        self.save()

    def block(self, stage: str, reason: str) -> None:
        """Pause: something needs attention. Never silently continue."""
        self._require_running(stage)
        self._stages[stage].update(status="blocked", reason=reason, finished_at=_now())
        self.manifest.data["status"] = "blocked"
        self.manifest.record_error(RuntimeError(f"{stage} blocked: {reason}"))
        self.save()

    def _require_running(self, stage: str) -> None:
        self._check_stage(stage)
        if self._stages[stage]["status"] != "running":
            raise GateError(f"'{stage}' is not running (it is {self._stages[stage]['status']}).")

    def approve(self, gate: str, meta: Optional[Dict[str, Any]] = None) -> None:
        if gate not in GATES:
            raise GateError(f"Unknown gate {gate!r}. Gates: {', '.join(GATES)}.")
        after, _ = GATES[gate]
        if self._stages[after]["status"] != "done":
            raise GateError(f"Nothing to approve yet: '{after}' is not finished "
                            f"(it is {self._stages[after]['status']}).")
        self._gates[gate] = {"approved": True, "approved_at": _now(), "approved_by": "owner", **(meta or {})}
        self.save()

    def gate_info(self, gate: str) -> Dict[str, Any]:
        return dict(self._gates[gate])

    def next_action(self) -> str:
        for stage in STAGES:
            status = self._stages[stage]["status"]
            if status == "blocked":
                return f"BLOCKED at '{stage}': {self._stages[stage].get('reason', '')}"
            if status == "running":
                return f"'{stage}' is running."
            if status == "pending":
                for gate, (_, locked) in GATES.items():
                    if locked == stage and not self._gates[gate]["approved"]:
                        return f"Waiting for YOUR approval: '{gate}' (review the output, then approve)."
                return f"Next stage: '{stage}'."
        return "All stages finished."

    def summary(self) -> str:
        req = self.manifest.data["request"]
        lines = [f"Job     : {self.manifest.data['job_id']}",
                 f"Topic   : {req['topic']} ({req['style']}, ~{req['target_minutes']} min)",
                 "Budget  : free-only (paid providers blocked)",
                 f"Spent   : ${self.ledger.total_cost_usd:.2f}", "", "Stages:"]
        for stage in STAGES:
            lines.append(f"  [{self._stages[stage]['status']:<7}] {stage}")
            for gate, (after, _) in GATES.items():
                if after == stage:
                    lines.append(f"  {'[approved]' if self._gates[gate]['approved'] else '[waiting ]'} "
                                 f"  gate: {gate}")
        lines += ["", f"Next    : {self.next_action()}"]
        return "\n".join(lines)
