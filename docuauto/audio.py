"""Placeholder sound track, synthesized by FFmpeg itself.

Phase 1 has no voice narration (that arrives in a later phase). To prove the
audio path works end to end, we synthesize a soft chord from three sine waves.
It is created by this project, so no music license is involved.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional, Union

from .ffmpeg_utils import run_ffmpeg

CHORD_HZ = (110.0, 164.81, 220.0)  # A2, E3, A3


def generate_ambient_audio(
    ffmpeg: str,
    out_path: Union[str, Path],
    duration: float,
    logger: Optional[logging.Logger] = None,
) -> None:
    fade = min(2.0, duration / 4)
    args = []
    for hz in CHORD_HZ:
        args += ["-f", "lavfi", "-i", f"sine=frequency={hz}:sample_rate=44100:duration={duration}"]
    graph = (
        "[0:a][1:a][2:a]amix=inputs=3:duration=longest,volume=2.5,"
        "tremolo=f=0.2:d=0.3,"
        f"afade=t=in:st=0:d={fade},afade=t=out:st={duration - fade}:d={fade},"
        "aformat=channel_layouts=stereo[a]"
    )
    args += ["-filter_complex", graph, "-map", "[a]", "-ar", "44100", str(out_path)]
    run_ffmpeg(ffmpeg, args, logger=logger)
