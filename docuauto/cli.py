"""Command-line entry point: `python -m docuauto <command>`.

Commands
  check    Show whether this computer/runner has what the sample test needs.
  sample   Build the ~60 second sample video (nothing is uploaded).
  verify   Run the automatic checks on an existing video file.
  new      Start a documentary job (topic + style). Free-only, nothing is generated yet.
  status   Show a job's stages, approvals and what to do next.
  approve  Approve a review gate so the next stage may start.
  providers  List the services we looked at, what they cost, and the free alternative.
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
from .errors import DocuAutoError
from .ffmpeg_utils import capabilities, ffmpeg_version, find_tool
from .frames import load_font
from .logging_setup import setup_logging
from .pipeline.job import GATES, MAX_MINUTES, MIN_MINUTES, STYLES, PipelineJob
from .providers.catalog import CATALOG
from .sample_video import create_sample_video
from .verify import verify_video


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
    new.add_argument("--minutes", type=int, default=10, help=f"target length ({MIN_MINUTES}-{MAX_MINUTES})")

    status = sub.add_parser("status", help="show a job")
    status.add_argument("job", type=Path, help="job folder (inside jobs/)")

    approve = sub.add_parser("approve", help="approve a review gate")
    approve.add_argument("job", type=Path)
    approve.add_argument("gate", choices=list(GATES))

    sub.add_parser("providers", help="list known services, costs and free alternatives")
    return parser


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
        if args.command == "status":
            print(PipelineJob.load(args.job).summary())
            return 0
        if args.command == "approve":
            job = PipelineJob.load(args.job)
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
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
