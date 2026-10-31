"""Provider interfaces: the plug-in points for every outside service.

To add a service, write one small class that fills in `info` and implements
the matching method(s). Nothing else in the app needs to change.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import ClassVar, List, Optional, Union

from ..assets import Asset

PathLike = Union[str, Path]


class CostClass(str, Enum):
    LOCAL_FREE = "local_free"   # runs on our own machine, no account needed
    FREE_TIER = "free_tier"     # outside service, free within a quota
    PAID = "paid"               # needs payment: ALWAYS blocked in this project


class Kind(str, Enum):
    LLM = "llm"
    VOICE = "voice"
    IMAGE = "image"
    VIDEO = "video"
    STOCK = "stock"
    MUSIC = "music"
    SOURCE = "source"


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    kind: Kind
    cost_class: CostClass
    secret_env: str = ""                 # NAME of the env variable holding its key (never the key)
    daily_quota: Optional[int] = None    # calls per day we allow ourselves (None = unlimited/local)
    quota_reset_tz: str = "UTC"          # when the provider's daily allowance resets
    license_note: str = ""
    notes: str = ""


class Provider(ABC):
    info: ClassVar[ProviderInfo]


@dataclass
class LLMResult:
    text: str
    units: int = 1


class LLMProvider(Provider):
    @abstractmethod
    def generate(self, prompt: str, *, system: str = "", json_mode: bool = False,
                 max_output_tokens: int = 8192, temperature: float = 0.7) -> LLMResult: ...


@dataclass
class AudioResult:
    path: str
    seconds: float


class VoiceProvider(Provider):
    @abstractmethod
    def synthesize(self, text: str, out_path: PathLike, *, voice: str = "") -> AudioResult:
        """One short passage (a sentence or two) -> an audio file with its exact length."""


class ImageProvider(Provider):
    @abstractmethod
    def generate(self, prompt: str, out_path: PathLike, *, size=(1920, 1080)) -> Asset: ...


class VideoProvider(Provider):
    @abstractmethod
    def generate(self, prompt: str, out_path: PathLike, *, seconds: float) -> Asset: ...


@dataclass
class StockHit:
    id: str
    title: str
    page_url: str
    download_url: str
    license: str
    moving: bool
    attribution: str = ""


class StockProvider(Provider):
    @abstractmethod
    def search(self, query: str, *, moving: bool) -> List[StockHit]: ...

    @abstractmethod
    def download(self, hit: StockHit, out_path: PathLike) -> Asset: ...


class MusicProvider(Provider):
    @abstractmethod
    def make_track(self, out_path: PathLike, *, seconds: float, mood: str) -> Asset: ...


@dataclass
class SourceDoc:
    """A piece of real source text we fetched, before it is saved into a job."""
    title: str
    url: str
    text: str
    provider: str
    kind: str                 # "encyclopedia", "user_supplied", ...
    license_note: str = ""


class SourceProvider(Provider):
    @abstractmethod
    def find(self, topic: str, *, limit: int = 3) -> List[SourceDoc]:
        """Return up to `limit` documents about the topic (may be empty)."""
