"""Small, careful wrappers around the ffmpeg and ffprobe programs."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Union

from .errors import FFmpegError, ToolNotFoundError

PathLike = Union[str, Path]
_STDERR_TAIL_LINES = 15


def find_tool(name: str, override: str = "") -> str:
    """Return the full path of a program, or raise a friendly error."""
    if override:
        found = shutil.which(override) or (override if Path(override).is_file() else None)
        if not found:
            raise ToolNotFoundError(
                f"The path you configured for {name} ({override!r}) does not exist. "
                f"Fix or remove the setting."
            )
        return str(found)
    found = shutil.which(name)
    if not found:
        raise ToolNotFoundError(
            f"{name} is not installed. The GitHub Actions workflow installs it "
            f"automatically; if you run locally, install FFmpeg first."
        )
    return found


def _tail(text: str) -> str:
    return "\n".join(text.strip().splitlines()[-_STDERR_TAIL_LINES:])


def run_ffmpeg(
    ffmpeg: str,
    args: Sequence[PathLike],
    *,
    cwd: Optional[PathLike] = None,
    timeout: int = 900,
    logger: Optional[logging.Logger] = None,
) -> None:
    """Run ffmpeg with the given arguments; raise FFmpegError on any failure."""
    command: List[str] = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    command += [str(a) for a in args]
    if logger:
        logger.debug("Running: %s", " ".join(command))
    try:
        proc = subprocess.run(
            command, cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise FFmpegError(f"FFmpeg took longer than {timeout} seconds and was stopped.", command) from None
    except OSError as exc:
        raise FFmpegError(f"FFmpeg could not be started: {exc}", command) from exc
    if proc.returncode != 0:
        raise FFmpegError(
            f"FFmpeg failed (exit code {proc.returncode}).", command, _tail(proc.stderr)
        )


def ffmpeg_version(ffmpeg: str) -> str:
    """First line of `ffmpeg -version`, e.g. 'ffmpeg version 6.1.1 ...'."""
    proc = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=30)
    first = proc.stdout.strip().splitlines()
    return first[0] if first else "unknown"


def capabilities(ffmpeg: str) -> Dict[str, bool]:
    """Which features this FFmpeg build supports (H.264, AAC, subtitle burn-in)."""

    def listing(flag: str) -> str:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", flag], capture_output=True, text=True, timeout=60
        )
        return proc.stdout

    encoders = listing("-encoders")
    filters = listing("-filters")
    return {
        "libx264": re.search(r"\s libx264 \s", encoders, re.X) is not None,
        "aac": re.search(r"\s aac \s", encoders, re.X) is not None,
        "subtitles_filter": re.search(r"\s subtitles \s", filters, re.X) is not None,
    }


def probe(ffprobe: str, path: PathLike) -> dict:
    """Return ffprobe's JSON description of a media file."""
    command = [
        ffprobe, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FFmpegError(f"ffprobe could not inspect the file: {exc}", command) from exc
    if proc.returncode != 0:
        raise FFmpegError("ffprobe could not read the file.", command, _tail(proc.stderr))
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise FFmpegError("ffprobe returned unreadable output.", command) from exc


def measure_max_volume(ffmpeg: str, path: PathLike, timeout: int = 120) -> Optional[float]:
    """Loudest peak in the audio, in dB (0 is the maximum). None if unknown."""
    command = [
        ffmpeg, "-hide_banner", "-nostdin", "-i", str(path),
        "-vn", "-af", "volumedetect", "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"max_volume:\s*(-inf|-?[\d.]+)\s*dB", proc.stderr)
    if not match:
        return None
    return float("-inf") if match.group(1) == "-inf" else float(match.group(1))
