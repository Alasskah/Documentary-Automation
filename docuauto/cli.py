"""Command-line entry point: `python -m docuauto <command>`.

Commands
  check    Show whether this computer/runner has what the sample test needs.
  sample   Build the ~60 second sample video (nothing is uploaded).
  verify   Run the automatic checks on an existing video file.
  new      Start a documentary job (topic + style). Free-only, nothing is generated yet.
  status   Show a job's stages, approvals and what to do next.
  approve  Approve a review gate so the next stage may start.
  providers  List the services we looked at, what they cost, and the free alternative.
  research   Gather real sources and extract evidence-checked claims (uses free Gemini).
  script     Write the documentary script from the verified research.
  factcheck  Check the script against the research.
  brain      Research + script + fact-check in one go, then stop for your approval.
  gemini-models  Ask Google which models your free key can use (generates nothing).
"""

from __future__ import annotations

import argparse
import platform
import sys
from pathlib import Path
from typing import List, Optional

import PIL

from . import __version__
from .config import MAX_DURATION_SECONDS, MIN_DURATION_SECONDS, load_settings
from .errors import DocuAutoError, NetworkError
from .ffmpeg_utils import capabilities, ffmpeg_version, find_tool
from .frames import load_font
from .logging_setup import redact_text, setup_logging
from .pipeline.job import GATES, MAX_MINUTES, MIN_MINUTES, STYLES, PipelineJob
from .providers.catalog import CATALOG
from .brain import stages
from .ledger import CostLedger  # noqa: F401  (kept for type clarity)
from .providers.gemini import KEY_ENV, GeminiProvider, list_models
from .providers.local_files import LocalFilesSource
from .providers.registry import ProviderRegistry
from .providers.wikipedia import WikipediaSource
from .quota import QuotaTracker
from .brain.llm import LLMRunner
from .sample_video import create_sample_video
from .verify import verify_video


def _minutes_arg(value: str) -> int:
    try:
        minutes = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"must be a whole number from {MIN_MINUTES} to {MAX_MINUTES}, not {value!r}") from None
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        raise argparse.ArgumentTypeError(f"must be from {MIN_MINUTES} to {MAX_MINUTES}, not {minutes}")
    return minutes


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docuauto", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"docuauto {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="check the environment")

    sample = sub.add_parser("sample", help="build the sample video")
    sample.add_argument("--duration", type=int,
                        help=f"length in seconds ({MIN_DURATION_SECONDS}-{MAX_DURATION_SECONDS}); "
                             "default from SAMPLE_DURATION_SECONDS or 60")
    sample.add_argument("--keep-temp", action="store_true", help="keep intermediate files")

    verify = sub.add_parser("verify", help="check an existing video")
    verify.add_argument("video", type=Path)
    verify.add_argument("--seconds", type=float, required=True, help="expected length in seconds")
    new = sub.add_parser("new", help="start a documentary job")
    new.add_argument("topic")
    new.add_argument("--style", default="history", choices=STYLES)
    new.add_argument("--minutes", type=_minutes_arg, default=10, help=f"target length ({MIN_MINUTES}-{MAX_MINUTES})")

    status = sub.add_parser("status", help="show a job")
    status.add_argument("job", type=Path, help="job folder (inside jobs/)")

    approve = sub.add_parser("approve", help="approve a review gate")
    approve.add_argument("job", type=Path)
    approve.add_argument("gate", choices=list(GATES))

    sub.add_parser("providers", help="list known services, costs and free alternatives")

    for name, helptext in (("research", "gather sources and extract verified claims"),
                           ("script", "write the script"), ("factcheck", "fact-check the script"),
                           ("brain", "research + script + fact-check")):
        cmd = sub.add_parser(name, help=helptext)
        cmd.add_argument("job", type=Path, help="job folder name or path")
        if name == "script":
            cmd.add_argument("--rewrite", action="store_true", help="write a fresh draft")
            cmd.add_argument("--notes", default="", help="optional direction for the rewrite (max 500 chars)")
        if name in ("factcheck", "brain"):
            cmd.add_argument("--no-ai-review", action="store_true", help="skip the advisory AI review pass")
    auto = sub.add_parser("auto", help="automatic weekly documentary: pick a topic, then research, script, fact-check")
    auto.add_argument("--dry-run", action="store_true", help="only show what would happen (no AI calls, nothing created)")
    auto.add_argument("--manual", action="store_true", help="started by hand: ignore the AUTO_SCHEDULE on/off switch")
    auto.add_argument("--clear-failures", action="store_true", help="acknowledge earlier failed runs so the schedule can continue")
    sub.add_parser("gemini-models", help="list the models your Gemini key can use")
    return parser


PRIVACY_NOTICE = (
    "Privacy note: on the FREE Gemini tier, Google may use what is sent to improve its products and human "
    "reviewers may read it. Only the topic and public source text are sent. Never add private text to inputs/."
)


def _resolve_job(settings, arg: Path) -> Path:
    """Accept a full path or just the job folder name inside the jobs folder."""
    if ".." in arg.parts:
        raise DocuAutoError("Job names cannot contain '..'. Use the job folder name shown by 'new'.")
    if arg.is_dir():
        return arg
    candidate = settings.jobs_dir / arg
    if candidate.is_dir():
        return candidate
    raise DocuAutoError(f"No job folder found for {str(arg)!r}. Run 'python -m docuauto new <topic>' first, "
                        f"or check the name in {settings.jobs_dir}/.")


def _make_runner(settings, job) -> LLMRunner:
    provider = GeminiProvider(settings.gemini_model, settings.gemini_daily_limit)
    ProviderRegistry().register(provider)    # refuses anything paid
    tracker = QuotaTracker(settings.state_dir / "quota.json")
    return LLMRunner(provider, tracker, job.ledger, job.dir / "checkpoints", on_call=job.save)


def _run_brain_command(args, settings) -> int:
    job = PipelineJob.load(_resolve_job(settings, args.job))
    print(PRIVACY_NOTICE + "\n")
    llm = _make_runner(settings, job)
    sources = [LocalFilesSource(job.dir / "inputs"), WikipediaSource()]
    use_ai = not getattr(args, "no_ai_review", False)
    try:
        if args.command == "research":
            stages.do_research(job, llm, sources)
        elif args.command == "script":
            stages.do_script(job, llm, rewrite=args.rewrite, notes=args.notes)
        elif args.command == "factcheck":
            stages.do_factcheck(job, llm, use_ai=use_ai)
        else:
            stages.run_brain(job, llm, sources, use_ai=use_ai)
    finally:
        print(f"AI calls this run: {llm.real_calls} (saved answers are reused for free)\n")
        print(PipelineJob.load(job.dir).summary())
    return 0


def _cmd_auto(args, settings) -> int:
    import os
    from . import scheduler
    enabled = args.manual or os.environ.get("AUTO_SCHEDULE", "").strip().lower() == "on"
    # A dry run makes no AI call, so it works without a key (a placeholder is never sent anywhere).
    env = {KEY_ENV: "dry-run-placeholder"} if args.dry_run else None
    provider = GeminiProvider(settings.gemini_model, min(settings.gemini_daily_limit, scheduler.MAX_DAILY_CALLS),
                              environ=env)
    ProviderRegistry().register(provider)
    out = scheduler.run_auto(
        jobs_dir=settings.jobs_dir, state_dir=settings.state_dir, provider=provider,
        sources_factory=lambda job: [LocalFilesSource(job.dir / "inputs"), WikipediaSource()],
        wikipedia=WikipediaSource(), enabled=enabled, dry_run=args.dry_run, clear_failures=args.clear_failures,
        trigger="manual" if args.manual else "schedule")
    report = redact_text(scheduler.render_report(out, trigger="manual" if args.manual else "schedule"))
    print(report)
    if not args.dry_run:
        (settings.state_dir / "schedule-last-run.md").parent.mkdir(parents=True, exist_ok=True)
        (settings.state_dir / "schedule-last-run.md").write_text(report, encoding="utf-8")
    return 1 if out.status == "failed" else 0


def _cmd_check(settings, log) -> int:
    ok = True
    print(f"docuauto {__version__}")
    print(f"Python  : {platform.python_version()}")
    print(f"Pillow  : {PIL.__version__}")
    _, font_label = load_font(40, settings.font_path)
    print(f"Font    : {font_label}")
    try:
        ffmpeg = find_tool("ffmpeg", settings.ffmpeg_path)
        ffprobe = find_tool("ffprobe", settings.ffprobe_path)
    except DocuAutoError as exc:
        print(f"FFmpeg  : MISSING - {exc}")
        return 1
    print(f"FFmpeg  : {ffmpeg_version(ffmpeg)}")
    print(f"ffprobe : {ffprobe}")
    caps = capabilities(ffmpeg)
    for key, label, required in (
        ("libx264", "H.264 encoder", True),
        ("aac", "AAC encoder", True),
        ("subtitles_filter", "Subtitle burn-in", False),
    ):
        state = "yes" if caps[key] else ("NO (required)" if required else "no (optional)")
        print(f"{label:<16}: {state}")
        ok = ok and (caps[key] or not required)
    try:
        settings.output_dir.mkdir(parents=True, exist_ok=True)
        print(f"Output  : {settings.output_dir} (writable)")
    except OSError as exc:
        print(f"Output  : cannot write to {settings.output_dir}: {exc}")
        ok = False
    print("Environment is ready." if ok else "Environment is NOT ready.")
    return 0 if ok else 1


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        settings = load_settings()
        log = setup_logging(settings.log_level)
        if args.command == "check":
            return _cmd_check(settings, log)
        if args.command == "sample":
            job_dir = create_sample_video(
                settings, duration_seconds=args.duration, keep_temp=args.keep_temp, logger=log)
            print(f"\nSample video: {job_dir / 'sample_video.mp4'}")
            print(f"Report      : {job_dir / 'report.md'}")
            return 0
        if args.command == "new":
            job = PipelineJob.create(settings.jobs_dir, args.topic, args.style, args.minutes)
            print(f"Created job: {job.dir}\n")
            print(job.summary())
            return 0
        if args.command in ("research", "script", "factcheck", "brain"):
            return _run_brain_command(args, settings)
        if args.command == "auto":
            return _cmd_auto(args, settings)
        if args.command == "gemini-models":
            import os
            key = os.environ.get(KEY_ENV, "").strip()
            if not key:
                raise DocuAutoError(f"{KEY_ENV} is not set. See docs/GEMINI_SETUP_IPHONE.md.")
            print("Models your key can use (confirm the one you pick is free in Google AI Studio):\n")
            try:
                names = list_models(key)
            except NetworkError as exc:
                hint = ("Google rejected the key. Check GEMINI_API_KEY is a valid AI Studio key."
                        if exc.status in (400, 401, 403) else "Could not reach Google's model list.")
                raise DocuAutoError(f"{hint} (HTTP {exc.status or 'no response'})") from None
            if not names:
                raise DocuAutoError("Google returned no usable text models for this key.")
            for name in names:
                print("  " + name)
            print(f"\nSet GEMINI_MODEL to one of the 'flash' models. Current setting: {settings.gemini_model}")
            return 0
        if args.command == "status":
            print(PipelineJob.load(_resolve_job(settings, args.job)).summary())
            return 0
        if args.command == "approve":
            job = PipelineJob.load(_resolve_job(settings, args.job))
            if args.gate == "script_review":
                stages.approve_script(job)
            else:
                job.approve(args.gate)
            print(f"Approved '{args.gate}'.\n")
            print(job.summary())
            return 0
        if args.command == "providers":
            print("Free-only mode. Anything marked PAID is blocked.\n")
            for e in CATALOG:
                tag = {"local_free": "FREE (local)", "free_tier": "FREE TIER", "paid": "PAID - BLOCKED"}[e.cost_class.value]
                print(f"[{tag}] {e.kind.value}: {e.name}")
                print(f"    {e.note}")
                if e.free_alternative:
                    print(f"    Free alternative: {e.free_alternative}")
            return 0
        if args.command == "verify":
            ffmpeg = find_tool("ffmpeg", settings.ffmpeg_path)
            ffprobe = find_tool("ffprobe", settings.ffprobe_path)
            result = verify_video(ffprobe, ffmpeg, args.video, expected_seconds=args.seconds)
            for check in result.checks:
                print(f"[{'pass' if check.passed else 'FAIL'}] {check.name}: {check.detail}")
            return 0 if result.passed else 1
    except DocuAutoError as exc:
        print(f"\nERROR: {redact_text(str(exc))}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
