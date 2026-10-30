"""Turn scene pictures into video clips and assemble the final video."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional, Sequence, Tuple, Union

from .ffmpeg_utils import run_ffmpeg

PathLike = Union[str, Path]

ZOOM_AMOUNT = 0.10     # picture slowly grows by 10% over the scene
FADE_SECONDS = 0.5     # fade in at the start and out at the end of each scene


def render_scene_clip(
    ffmpeg: str,
    image: PathLike,
    out_path: PathLike,
    *,
    size: Tuple[int, int],
    fps: int,
    seconds: float,
    logger: Optional[logging.Logger] = None,
) -> None:
    """One still picture -> a short clip with a slow zoom and fades.

    Saved with a fast, high-quality setting because it is only an
    intermediate file; the final pass compresses it properly.
    """
    width, height = size
    frames = round(seconds * fps)
    fade_out_start = max(0.0, seconds - FADE_SECONDS)
    video_filter = (
        f"scale={width * 2}:{height * 2}:flags=lanczos,"
        f"zoompan=z='1+{ZOOM_AMOUNT}*on/{frames}':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps},"
        f"fade=t=in:st=0:d={FADE_SECONDS},fade=t=out:st={fade_out_start}:d={FADE_SECONDS},"
        "format=yuv420p"
    )
    run_ffmpeg(
        ffmpeg,
        ["-i", image, "-vf", video_filter, "-frames:v", frames, "-r", fps,
         "-c:v", "libx264", "-preset", "ultrafast", "-crf", 18, "-pix_fmt", "yuv420p", out_path],
        logger=logger,
    )


def assemble_final_video(
    ffmpeg: str,
    clips: Sequence[PathLike],
    audio: PathLike,
    out_path: PathLike,
    *,
    work_dir: PathLike,
    job_dir: PathLike,
    srt_name: Optional[str],
    logger: Optional[logging.Logger] = None,
) -> None:
    """Join the clips, add the audio and (optionally) burn in subtitles.

    `srt_name` is the subtitle file name inside `job_dir`. FFmpeg runs with
    `job_dir` as its working folder so the subtitle path stays simple and
    needs no tricky escaping. Pass None to skip subtitles.
    """
    # FFmpeg runs inside job_dir, so every path handed to it must be absolute.
    list_file = (Path(work_dir) / "clips.txt").resolve()
    list_file.write_text(
        "".join(f"file '{Path(c).resolve().as_posix()}'\n" for c in clips), encoding="utf-8"
    )
    args = ["-f", "concat", "-safe", "0", "-i", list_file, "-i", audio]
    if srt_name:
        style = "FontSize=14,Outline=2,Shadow=0,MarginV=30"
        args += ["-vf", f"subtitles={srt_name}:force_style='{style}'"]
    args += [
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", 23, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
        Path(out_path).resolve(),
    ]
    run_ffmpeg(ffmpeg, args, cwd=job_dir, logger=logger)


def extract_preview(
    ffmpeg: str,
    video: PathLike,
    out_path: PathLike,
    at_seconds: float,
    logger: Optional[logging.Logger] = None,
) -> None:
    """Save one frame as a JPEG so the result can be glanced at quickly."""
    run_ffmpeg(
        ffmpeg,
        ["-ss", at_seconds, "-i", video, "-frames:v", 1, "-q:v", 3, out_path],
        logger=logger,
    )
