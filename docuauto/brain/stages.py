"""Runs the brain stages inside a job: state, pauses, approvals.

Rules this file enforces:
- A stage that hits the free allowance or any problem is marked BLOCKED with the reason; nothing is skipped or faked.
- Re-running is safe: saved AI answers are reused, so finished work is never paid for (in allowance) twice.
- The script gate can only be approved after the fact-check PASSED, and the approval is tied to a fingerprint
  of the exact script and research, so a later change cancels it.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable, Optional, Sequence

from ..errors import BrainError, GateError
from ..pipeline.job import PipelineJob
from ..providers.base import SourceProvider
from .factcheck import run_factcheck
from .llm import LLMRunner
from .models import load_claims, read_json
from .research import run_research
from .script import run_script


def _prepare(job: PipelineJob, stage: str) -> None:
    """Start a stage; a stage left 'running' by a crashed run is first marked interrupted."""
    if job.stage_status(stage) == "running":
        job.block(stage, "A previous run was interrupted.")
    job.start(stage)


def _guarded(job: PipelineJob, stage: str, work: Callable[[], object]):
    try:
        result = work()
    except BaseException as exc:   # noqa: BLE001 - recorded, then re-raised unchanged
        if job.stage_status(stage) == "running":
            job.block(stage, str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__)
        raise
    job.complete(stage)
    return result


def do_research(job: PipelineJob, llm: LLMRunner, sources: Sequence[SourceProvider]):
    _prepare(job, "research")
    return _guarded(job, "research", lambda: run_research(job, llm, sources))


def do_script(job: PipelineJob, llm: LLMRunner, *, rewrite: bool = False, notes: str = "") -> dict:
    if job.stage_status("research") != "done":
        raise GateError("Research must finish first. Run: research <job>")
    attempts = job.manifest.data.setdefault("brain", {}).get("script_attempts", 0)
    if job.stage_status("script") == "done" and not rewrite:
        raise GateError("A script already exists. Use --rewrite (optionally with --notes) to write a new draft.")
    attempt = attempts + 1 if rewrite else attempts
    job.manifest.data["brain"]["script_attempts"] = attempt
    claims = load_claims(job.dir)
    _prepare(job, "script")
    return _guarded(job, "script", lambda: run_script(job, llm, claims, attempt=attempt, notes=notes))


def do_factcheck(job: PipelineJob, llm: LLMRunner, *, use_ai: bool = True) -> dict:
    if job.stage_status("script") != "done":
        raise GateError("Write the script first. Run: script <job>")
    claims = load_claims(job.dir)
    attempt = job.manifest.data.get("brain", {}).get("script_attempts", 0)
    _prepare(job, "fact_check")
    return _guarded(job, "fact_check", lambda: run_factcheck(job, llm, claims, attempt=attempt, use_ai=use_ai))


def run_brain(job: PipelineJob, llm: LLMRunner, sources: Sequence[SourceProvider], *, use_ai: bool = True) -> None:
    """Research -> script -> fact-check, skipping stages already done. Stops at your approval gate."""
    if job.stage_status("research") != "done":
        do_research(job, llm, sources)
    if job.stage_status("script") != "done":
        do_script(job, llm)
    if job.stage_status("fact_check") != "done":
        do_factcheck(job, llm, use_ai=use_ai)


# ------------------------------------------------------------------ approval
def script_fingerprint(job: PipelineJob) -> str:
    digest = hashlib.sha256()
    for rel in ("script/script.json", "research/claims.json"):
        digest.update((Path(job.dir) / rel).read_bytes())
    return digest.hexdigest()


def approve_script(job: PipelineJob) -> None:
    result_file = Path(job.dir) / "script" / "factcheck.json"
    if job.stage_status("fact_check") != "done" or not result_file.is_file():
        raise GateError("Nothing to approve yet: the fact-check has not passed. Run: brain <job>")
    if read_json(result_file).get("status") != "passed":
        raise GateError("The fact-check did not pass, so the script cannot be approved. Run: script <job> --rewrite")
    job.approve("script_review", {"fingerprint": script_fingerprint(job)})


def approval_is_current(job: PipelineJob) -> bool:
    """True only if the script was approved AND is byte-for-byte what was approved."""
    if not job.gate_approved("script_review"):
        return False
    try:
        return job.gate_info("script_review").get("fingerprint") == script_fingerprint(job)
    except OSError:
        return False
