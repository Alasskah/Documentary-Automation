"""Automatic documentary scheduling: pick a topic, start ONE job a week, run research + script + fact-check.

What this does (and never does):
- It only ever starts the brain stages (research, script, fact-check). It stops at YOUR approval gate.
  It never approves anything, and it contains no upload, publish or YouTube code.
- Free only: every AI call goes through LLMRunner, which counts it (retries included) against a daily cap of
  at most MAX_DAILY_CALLS (20) shared with manual runs, and stops when the cap is reached.
- A failed job is recorded with its reason and is NEVER retried automatically. Two failures in a row pause
  the whole schedule until you acknowledge them. A job that merely hit the daily allowance is "paused" and is
  resumed later (saved answers are reused, so nothing is repeated).
- Every decision is recorded in state/schedule.json (topic, job, sources, calls used, status).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .brain import stages
from .brain.llm import LLMRunner
from .brain.models import read_json, write_json
from .errors import BrainError, DocuAutoError, NetworkError, QuotaExceeded
from .ledger import CostLedger
from .logging_setup import redact_text
from .pipeline.job import STYLES, PipelineJob
from .providers.base import LLMProvider, SourceProvider
from .quota import QuotaTracker

MAX_DAILY_CALLS = 20          # hard ceiling, whatever GEMINI_DAILY_REQUEST_LIMIT says
NEW_RUN_MIN_CALLS = 12        # a new documentary needs roughly this many calls; below it we wait for tomorrow
RESUME_MIN_CALLS = 3
DAYS_BETWEEN_NEW = 7
MAX_CONSECUTIVE_FAILURES = 2
DEFAULT_MINUTES = 12
MIN_SCORE = 6.0               # out of 10; below this we start nothing rather than make a weak film
SHORTLIST = 6                 # candidates whose Wikipedia coverage we check
MIN_SOURCE_DOCS, MIN_SOURCE_CHARS = 2, 8000
WEIGHTS = {"interest": 0.30, "originality": 0.25, "storytelling": 0.25, "availability": 0.20}
NICHES = {"history": "history", "mystery": "unsolved mysteries", "true-story": "true stories",
          "nature": "nature and natural history"}

_STOP = {"the", "a", "an", "of", "and", "in", "on", "at", "to", "for", "story", "true", "mystery",
         "ghost", "lost", "secret", "secrets", "tale", "history", "real", "untold", "strange", "vs"}


# ---------------------------------------------------------------- topic evaluation (no AI needed)
def topic_tokens(topic: str) -> frozenset:
    words = re.findall(r"[a-z0-9]+", topic.lower())
    return frozenset(w for w in words if w not in _STOP and len(w) > 1)


def is_duplicate(topic: str, known: Sequence[str]) -> Optional[str]:
    """Return the earlier topic this one repeats, or None. Catches 'Mary Celeste' vs 'The ghost ship Mary Celeste'."""
    mine = topic_tokens(topic)
    if not mine:
        return None
    for other in known:
        theirs = topic_tokens(other)
        if not theirs:
            continue
        inter = len(mine & theirs)
        if inter and (mine <= theirs or theirs <= mine or inter / len(mine | theirs) >= 0.6):
            return other
    return None


def availability_score(docs: Sequence[Any]) -> float:
    """0-10 from how much public source text Wikipedia gives us (pages and characters). Measured, not guessed."""
    if not docs:
        return 0.0
    chars = sum(len(getattr(d, "text", "")) for d in docs)
    return round(10 * (0.5 * min(len(docs), 3) / 3 + 0.5 * min(chars, 40_000) / 40_000), 1)


def final_score(interest: float, originality: float, storytelling: float, availability: float) -> float:
    return round(WEIGHTS["interest"] * interest + WEIGHTS["originality"] * originality +
                 WEIGHTS["storytelling"] * storytelling + WEIGHTS["availability"] * availability, 2)


def _validate_candidates(data: Any) -> None:
    items = data.get("candidates") if isinstance(data, dict) else None
    if not isinstance(items, list) or not 3 <= len(items) <= 15:
        raise BrainError("Expected a 'candidates' list of 3 to 15 topics.")
    for c in items:
        if not isinstance(c, dict) or not isinstance(c.get("topic"), str) or not 3 <= len(c["topic"].strip()) <= 120:
            raise BrainError("Each candidate needs a 'topic' of 3 to 120 characters.")
        if c.get("style") not in STYLES:
            raise BrainError(f"Each candidate needs a 'style' from: {', '.join(STYLES)}.")
        for key in ("interest", "originality", "storytelling"):
            if not isinstance(c.get(key), (int, float)) or isinstance(c.get(key), bool) or not 1 <= c[key] <= 10:
                raise BrainError(f"Each candidate needs a number 1-10 for '{key}'.")


def discovery_prompt(avoid: Sequence[str]) -> str:
    niches = "; ".join(f"{k} ({v})" for k, v in NICHES.items())
    avoid_text = "\n".join(f"- {t}" for t in avoid[-60:]) or "- (none yet)"
    return (
        "[TASK:discover_topics]\n"
        "You help plan a faceless YouTube documentary channel. Suggest 8 documentary topics.\n"
        f"Niches (use a mix; 'style' must be one of these keys): {niches}.\n"
        "Rules:\n"
        "- Every topic must be well documented in public encyclopedic sources (it will be researched from Wikipedia).\n"
        "- Prefer events or places at least 50 years old. No living private individuals, no recent crimes or tragedies, "
        "no graphic-violence focus, no conspiracy theories presented as fact.\n"
        "- Prefer a specific, original angle over the most famous cliché, but the subject must still have real source material.\n"
        "- Do NOT suggest anything similar to these topics we already used or rejected:\n"
        f"{avoid_text}\n"
        "Reply with ONLY JSON: {\"candidates\": [{\"topic\": \"short specific title\", \"style\": \"history|mystery|true-story|nature\", "
        "\"interest\": 1-10 audience appeal, \"originality\": 1-10 freshness versus common YouTube topics, "
        "\"storytelling\": 1-10 narrative potential, \"hook\": \"one sentence\"}]}"
    )


@dataclass
class Evaluated:
    topic: str
    style: str
    hook: str
    interest: float
    originality: float
    storytelling: float
    availability: float = 0.0
    score: float = 0.0
    docs: int = 0
    chars: int = 0
    rejected: str = ""

    def brief(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in ("topic", "style", "interest", "originality", "storytelling",
                                              "availability", "score", "docs", "chars", "rejected")}


def evaluate_candidates(raw: Sequence[dict], known: Sequence[str], wikipedia: SourceProvider) -> List[Evaluated]:
    """Score candidates. Duplicates are removed; Wikipedia coverage is measured for the best few only."""
    seen: List[str] = list(known)
    evaluated: List[Evaluated] = []
    for c in raw:
        ev = Evaluated(topic=" ".join(c["topic"].split()), style=c["style"], hook=str(c.get("hook", ""))[:200],
                       interest=float(c["interest"]), originality=float(c["originality"]),
                       storytelling=float(c["storytelling"]))
        repeat = is_duplicate(ev.topic, seen)
        if repeat:
            ev.rejected = f"too similar to an earlier topic ({repeat})"
        else:
            seen.append(ev.topic)   # also stops two near-identical candidates both being considered
        evaluated.append(ev)
    open_ones = sorted((e for e in evaluated if not e.rejected),
                       key=lambda e: e.interest + e.originality + e.storytelling, reverse=True)
    for ev in open_ones[:SHORTLIST]:
        try:
            docs = wikipedia.find(ev.topic, limit=3)
        except NetworkError as exc:
            ev.rejected = f"could not check sources ({exc.status or 'no response'})"
            continue
        ev.docs, ev.chars = len(docs), sum(len(d.text) for d in docs)
        ev.availability = availability_score(docs)
        ev.score = final_score(ev.interest, ev.originality, ev.storytelling, ev.availability)
        if ev.docs < MIN_SOURCE_DOCS or ev.chars < MIN_SOURCE_CHARS:
            ev.rejected = f"not enough public source text ({ev.docs} pages, {ev.chars} characters)"
    for ev in open_ones[SHORTLIST:]:
        ev.rejected = "not shortlisted"
    return evaluated


def choose(evaluated: Sequence[Evaluated]) -> Optional[Evaluated]:
    ok = [e for e in evaluated if not e.rejected and e.score >= MIN_SCORE]
    return max(ok, key=lambda e: e.score) if ok else None


# ---------------------------------------------------------------- the record of what was done
def _iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


class Registry:
    """state/schedule.json: one record per automatic run, plus topics already seen. Atomic writes."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.data: Dict[str, Any] = {"version": 1, "runs": [], "topics_seen": [], "failures_acknowledged_after": 0}
        if self.path.is_file():
            try:
                loaded = read_json(self.path)
                if isinstance(loaded, dict) and isinstance(loaded.get("runs"), list):
                    self.data.update(loaded)
            except (OSError, ValueError):
                pass

    @property
    def runs(self) -> List[Dict[str, Any]]:
        return self.data["runs"]

    def save(self) -> None:
        write_json(self.path, self.data)

    def see_topics(self, topics: Sequence[str]) -> None:
        seen = self.data["topics_seen"]
        for t in topics:
            if t not in seen:
                seen.append(t)
        self.data["topics_seen"] = seen[-200:]

    def consecutive_failures(self) -> int:
        count = 0
        for run in reversed(self.runs[self.data.get("failures_acknowledged_after", 0):]):
            if run["status"] == "failed":
                count += 1
            else:
                break
        return count

    def acknowledge_failures(self) -> None:
        self.data["failures_acknowledged_after"] = len(self.runs)

    def last_started(self) -> Optional[datetime]:
        times = [datetime.fromisoformat(r["started_at"]) for r in self.runs if r.get("started_at")]
        return max(times) if times else None

    def paused_run(self) -> Optional[Dict[str, Any]]:
        for run in reversed(self.runs):
            if run["status"] == "paused_quota":
                return run
        return None


@dataclass
class Decision:
    action: str            # "new", "resume", "skip"
    reason: str
    run: Optional[Dict[str, Any]] = None


def plan(registry: Registry, *, now: datetime, enabled: bool, remaining: int) -> Decision:
    """Decide what an automatic check should do. Pure logic: no network, no AI."""
    if not enabled:
        return Decision("skip", "Automatic runs are switched off (set the repository variable AUTO_SCHEDULE to 'on').")
    fails = registry.consecutive_failures()
    if fails >= MAX_CONSECUTIVE_FAILURES:
        return Decision("skip", f"Paused after {fails} failed runs in a row. Read their reasons in state/schedule.json, "
                                f"fix the cause, then run the scheduler by hand with 'clear_failures' ticked.")
    paused = registry.paused_run()
    if paused and remaining >= RESUME_MIN_CALLS:
        return Decision("resume", f"Resuming {paused['job_id']}, which paused when the daily allowance ran out.", paused)
    if paused:
        return Decision("skip", f"{paused['job_id']} is paused for the daily allowance and only {remaining} calls remain today.")
    last = registry.last_started()
    if last is not None and now - last < timedelta(days=DAYS_BETWEEN_NEW):
        due = (last + timedelta(days=DAYS_BETWEEN_NEW)).date().isoformat()
        return Decision("skip", f"One new documentary per week: the last one started {last.date().isoformat()}; next on or after {due}.")
    if remaining < NEW_RUN_MIN_CALLS:
        return Decision("skip", f"Only {remaining} AI calls remain today (a new documentary needs about {NEW_RUN_MIN_CALLS}). Will check again tomorrow.")
    return Decision("new", "Time for a new documentary.")


# ---------------------------------------------------------------- running it
@dataclass
class Outcome:
    status: str
    message: str
    job_id: str = ""
    topic: str = ""
    calls: int = 0
    remaining: int = 0
    lines: List[str] = field(default_factory=list)


def _known_topics(jobs_dir: Path, registry: Registry) -> List[str]:
    topics = list(registry.data["topics_seen"])
    if Path(jobs_dir).is_dir():
        for job_json in sorted(Path(jobs_dir).glob("*/job.json")):
            try:
                topic = read_json(job_json).get("request", {}).get("topic")
            except (OSError, ValueError):
                continue
            if topic:
                topics.append(topic)
    return topics


def _sources_of(job: PipelineJob) -> List[Dict[str, str]]:
    path = job.dir / "research" / "sources.json"
    if not path.is_file():
        return []
    try:
        return [{"id": s["id"], "title": s["title"], "url": s["url"]} for s in read_json(path)]
    except (OSError, ValueError, KeyError):
        return []


def _factcheck_status(job: PipelineJob) -> str:
    path = job.dir / "script" / "factcheck.json"
    try:
        return str(read_json(path).get("status", "unknown"))
    except (OSError, ValueError):
        return "not run"


def run_auto(
    *, jobs_dir: Path, state_dir: Path, provider: LLMProvider, sources_factory: Callable[[PipelineJob], List[SourceProvider]],
    wikipedia: SourceProvider, now: Optional[datetime] = None, enabled: bool = False, dry_run: bool = False,
    clear_failures: bool = False, minutes: int = DEFAULT_MINUTES, trigger: str = "schedule",
) -> Outcome:
    now = now or datetime.now(timezone.utc)
    registry = Registry(Path(state_dir) / "schedule.json")
    tracker = QuotaTracker(Path(state_dir) / "quota.json", now_fn=lambda: now)
    info = provider.info
    if info.daily_quota is None or info.daily_quota > MAX_DAILY_CALLS:
        raise DocuAutoError(f"The scheduler requires a daily cap of at most {MAX_DAILY_CALLS} AI calls.")
    out = Outcome("skipped", "")

    if clear_failures and not dry_run:
        registry.acknowledge_failures()
        registry.save()
        out.lines.append("Earlier failures acknowledged; the schedule may start new runs again.")

    # A run still marked 'running' means an earlier run was cut off. Record it as failed; never retry it.
    for run in ([] if dry_run else registry.runs):
        if run["status"] == "running":
            run.update(status="failed", reason="The run was interrupted (cancelled or timed out). Progress is kept in the job folder; it will not be retried automatically.")
            registry.save()

    remaining = tracker.remaining(info) or 0
    decision = plan(registry, now=now, enabled=enabled, remaining=remaining)
    out.remaining = remaining
    out.lines.append(f"Decision: {decision.action} - {decision.reason}")
    if dry_run:
        out.message = f"DRY RUN (no AI calls, nothing created). {decision.reason}"
        out.status = "dry_run:" + decision.action
        return out
    if decision.action == "skip":
        out.message = decision.reason
        return out

    used_before = tracker.used(info)
    run: Dict[str, Any]
    if decision.action == "resume":
        run = decision.run  # type: ignore[assignment]
        job = PipelineJob.load(Path(jobs_dir) / run["job_id"])
        out.lines.append(f"Resuming job {run['job_id']} ({run['topic']}).")
    else:
        discovery_cache = Path(state_dir) / "schedule-cache"
        runner = LLMRunner(provider, tracker, CostLedger(), discovery_cache)
        known = _known_topics(jobs_dir, registry)
        try:
            found = runner.ask_json("discover_topics", discovery_prompt(known), _validate_candidates,
                                    salt=now.strftime("%G-W%V"), max_output_tokens=4096, temperature=0.9)
        except QuotaExceeded as exc:
            return _finish_early(out, tracker, info, used_before, f"Stopped safely before starting: {exc}")
        except DocuAutoError as exc:
            return _finish_early(out, tracker, info, used_before, f"Topic discovery failed: {redact_text(str(exc))}")
        evaluated = evaluate_candidates(found["candidates"], known, wikipedia)
        for ev in evaluated:
            out.lines.append(f"  candidate: {ev.topic} [{ev.style}] score={ev.score} "
                             f"(interest {ev.interest:g}, originality {ev.originality:g}, story {ev.storytelling:g}, "
                             f"sources {ev.availability:g}){' REJECTED: ' + ev.rejected if ev.rejected else ''}")
        pick = choose(evaluated)
        if pick is None:
            registry.see_topics([e.topic for e in evaluated])
            registry.save()
            return _finish_early(out, tracker, info, used_before,
                                 f"No topic reached the minimum score of {MIN_SCORE}. Nothing was started; "
                                 f"the next check will ask for different ideas.")
        job = PipelineJob.create(jobs_dir, pick.topic, pick.style, minutes, now=now)
        run = {"run_id": now.strftime("%Y%m%d-%H%M%S"), "started_at": _iso(now), "trigger": trigger,
               "topic": pick.topic, "style": pick.style, "minutes": minutes, "job_id": job.dir.name,
               "status": "running", "scores": pick.brief(), "considered": [e.brief() for e in evaluated],
               "sources": [], "gemini_calls": 0, "reason": ""}
        registry.runs.append(run)
        registry.see_topics([pick.topic])
        registry.save()          # the job is on record BEFORE any further work, so a crash can never lead to a duplicate
        out.lines.append(f"Selected: {pick.topic} (score {pick.score}). Job: {job.dir.name}")

    job_runner = LLMRunner(provider, tracker, job.ledger, job.dir / "checkpoints", on_call=job.save)
    run["status"] = "running"
    try:
        stages.run_brain(job, job_runner, sources_factory(job))
        run.update(status="awaiting_review", reason="")
        out.message = (f"Research, script and fact-check finished (fact-check: {_factcheck_status(job)}). "
                       f"Waiting for YOUR review; nothing was approved or published.")
    except QuotaExceeded as exc:
        run.update(status="paused_quota", reason=redact_text(str(exc)).splitlines()[0][:300])
        out.message = "Paused safely: the daily allowance ran out. Progress is saved and will resume automatically."
    except Exception as exc:  # noqa: BLE001 - every failure is recorded with its reason, then not retried
        reason = redact_text(str(exc) or type(exc).__name__).splitlines()[0][:300]
        run.update(status="failed", reason=reason)
        out.message = f"FAILED: {reason}. Progress is kept in the job folder; this job will not be retried automatically."
    run["gemini_calls"] = run.get("gemini_calls", 0) + (tracker.used(info) - used_before)
    run["sources"] = _sources_of(job)
    run["finished_at"] = _iso(datetime.now(timezone.utc))
    registry.save()
    out.status, out.job_id, out.topic = run["status"], run["job_id"], run["topic"]
    out.calls, out.remaining = tracker.used(info) - used_before, tracker.remaining(info) or 0
    return out


def _finish_early(out: Outcome, tracker: QuotaTracker, info, used_before: int, message: str) -> Outcome:
    out.message = message
    out.status = "skipped"
    out.calls, out.remaining = tracker.used(info) - used_before, tracker.remaining(info) or 0
    return out


def render_report(out: Outcome, *, trigger: str) -> str:
    lines = [f"# Automatic documentary run ({trigger})", "", f"**Result:** {out.status}", "", out.message, ""]
    if out.job_id:
        lines += [f"- Job: `{out.job_id}`", f"- Topic: {out.topic}"]
    lines += [f"- AI calls used by this run (retries included): {out.calls}",
              f"- Calls left today (cap {MAX_DAILY_CALLS}): {out.remaining}",
              "- Cost: $0.00 (free-only; nothing uploaded or published)", "", "## Details", ""]
    lines += [f"    {l}" for l in out.lines]
    return "\n".join(lines) + "\n"
