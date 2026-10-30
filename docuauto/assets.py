"""What a visual really is.

Every picture or clip in a documentary is recorded with its true kind, so the
report can say honestly how much real video the film contains. A still image
with a camera move is NEVER counted as a video clip.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Optional


class AssetKind(str, Enum):
    REAL_VIDEO_CLIP = "real_video_clip"   # genuine moving footage (stock/archival)
    ARCHIVAL_PHOTO = "archival_photo"     # real photograph, still
    AI_IMAGE = "ai_image"                 # generated still
    AI_VIDEO = "ai_video"                 # generated moving clip
    PLACEHOLDER = "placeholder"           # explicit stand-in; blocks "final" status


MOVING_KINDS = {AssetKind.REAL_VIDEO_CLIP, AssetKind.AI_VIDEO}


@dataclass(frozen=True)
class Asset:
    kind: AssetKind
    path: str
    provider: str
    license: str                 # license as recorded on the download date
    source_url: str = ""
    attribution: str = ""
    prompt: str = ""
    is_reconstruction: bool = False   # AI depiction of a real event: label on screen

    @property
    def is_moving(self) -> bool:
        return self.kind in MOVING_KINDS

    def honest_label(self) -> str:
        """Plain-words description used in reports."""
        if self.is_moving:
            return "moving footage" if self.kind is AssetKind.REAL_VIDEO_CLIP else "AI-generated clip"
        base = {
            AssetKind.ARCHIVAL_PHOTO: "real photo",
            AssetKind.AI_IMAGE: "AI-generated image",
            AssetKind.PLACEHOLDER: "PLACEHOLDER",
        }[self.kind]
        return f"{base}, still with camera move" if self.kind is not AssetKind.PLACEHOLDER else base

    def to_dict(self) -> dict:
        data = asdict(self)
        data["kind"] = self.kind.value
        return data


def summarize(assets: "list[Asset]") -> dict:
    """Counts by kind plus flags the report must show."""
    counts = {k.value: 0 for k in AssetKind}
    for asset in assets:
        counts[asset.kind.value] += 1
    return {
        "counts": counts,
        "moving": sum(1 for a in assets if a.is_moving),
        "stills_with_camera_move": sum(1 for a in assets if not a.is_moving
                                       and a.kind is not AssetKind.PLACEHOLDER),
        "placeholders": counts[AssetKind.PLACEHOLDER.value],
        "can_be_final": counts[AssetKind.PLACEHOLDER.value] == 0,
    }
