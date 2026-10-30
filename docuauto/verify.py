"""Automatic checks on the finished video."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple, Union

from .errors import VerificationError
from .ffmpeg_utils import measure_max_volume, probe

MAX_SIZE_MB = 100
MIN_AUDIBLE_DB = -50.0


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class VerificationResult:
    checks: List[Check] = field(default_factory=list)
    facts: dict = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks)

    def add(self, name: str, passed: bool, detail: str) -> None:
        self.checks.append(Check(name, bool(passed), detail))

    def raise_if_failed(self) -> None:
        if not self.passed:
            failed = "; ".join(f"{c.name}: {c.detail}" for c in self.checks if not c.passed)
            raise VerificationError(f"The finished video failed its automatic checks - {failed}")


def verify_video(
    ffprobe: str,
    ffmpeg: str,
    path: Union[str, Path],
    *,
    expected_seconds: float,
    tolerance_seconds: float = 2.0,
    expected_size: Optional[Tuple[int, int]] = None,
) -> VerificationResult:
    result = VerificationResult()
    file_path = Path(path)

    exists = file_path.is_file() and file_path.stat().st_size > 0
    result.add("File exists", exists, str(file_path.name) if exists else "missing or empty")
    if not exists:
        return result

    size_mb = file_path.stat().st_size / (1024 * 1024)
    result.facts["size_mb"] = round(size_mb, 2)
    result.add(f"File size under {MAX_SIZE_MB} MB", size_mb < MAX_SIZE_MB, f"{size_mb:.1f} MB")

    try:
        info = probe(ffprobe, file_path)
    except Exception as exc:  # unreadable file: report as a failed check
        result.add("File is a readable video", False, str(exc).splitlines()[0])
        return result
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    result.add("Has a picture track", video is not None, "found" if video else "no video stream")
    result.add("Has a sound track", audio is not None, "found" if audio else "no audio stream")

    if video:
        result.facts.update(
            video_codec=video.get("codec_name"),
            width=video.get("width"),
            height=video.get("height"),
            pixel_format=video.get("pix_fmt"),
        )
        result.add("Picture is H.264", video.get("codec_name") == "h264", str(video.get("codec_name")))
        result.add("Pixel format plays on phones (yuv420p)",
                   video.get("pix_fmt") == "yuv420p", str(video.get("pix_fmt")))
        if expected_size:
            actual = (video.get("width"), video.get("height"))
            result.add("Resolution matches", actual == tuple(expected_size),
                       f"{actual[0]}x{actual[1]}")
    if audio:
        result.facts["audio_codec"] = audio.get("codec_name")
        result.add("Sound is AAC", audio.get("codec_name") == "aac", str(audio.get("codec_name")))

    try:
        duration = float(info.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        duration = None
    result.facts["duration_seconds"] = round(duration, 2) if duration is not None else None
    result.add(
        f"Length is {expected_seconds:g}s (+/-{tolerance_seconds:g}s)",
        duration is not None and abs(duration - expected_seconds) <= tolerance_seconds,
        f"{duration:.2f}s" if duration is not None else "unknown",
    )

    if audio:
        peak = measure_max_volume(ffmpeg, file_path)
        result.facts["audio_peak_db"] = peak
        result.add(
            "Sound is audible (not silent)",
            peak is not None and peak > MIN_AUDIBLE_DB,
            "could not measure" if peak is None else f"peak {peak:.1f} dB",
        )
    return result
