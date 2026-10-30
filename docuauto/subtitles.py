"""Subtitle (SRT) creation with exact timings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence, Union

from .content import Scene


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def format_timestamp(seconds: float) -> str:
    """Seconds -> SRT time stamp 'HH:MM:SS,mmm'."""
    total_ms = max(0, round(seconds * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def build_cues(
    scenes: Sequence[Scene], scene_seconds: float, lead: float = 0.4, tail: float = 0.4
) -> List[Cue]:
    """One cue per scene, inset slightly so it does not collide with the fade."""
    cues = []
    for index, scene in enumerate(scenes):
        scene_start = index * scene_seconds
        cues.append(
            Cue(scene_start + lead, scene_start + scene_seconds - tail, scene.narration)
        )
    return cues


def write_srt(cues: Sequence[Cue], path: Union[str, Path]) -> None:
    blocks = []
    for number, cue in enumerate(cues, start=1):
        blocks.append(
            f"{number}\n{format_timestamp(cue.start)} --> {format_timestamp(cue.end)}\n{cue.text}\n"
        )
    Path(path).write_text("\n".join(blocks), encoding="utf-8")
