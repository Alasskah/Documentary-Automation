"""Settings, read from environment variables (and an optional local .env file).

Phase 1 needs no secrets. Nothing here ever reads or stores credentials.
Real environment variables always win over values in a .env file.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, MutableMapping, Optional, Mapping, Union

from .errors import ConfigError

VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")

# Gemini model names change often and Google's pricing page could not be used to confirm
# today's free list (the official page reachable in testing was an old snapshot). So we do NOT
# claim a verified list. Instead we only refuse model families that are known NOT to be plain
# text models or are reported as paid-only. The real $0 protection is using an API key from a
# Google project with NO billing account: over-quota requests then fail instead of charging.
# Run `python -m docuauto gemini-models` to see which models your own key can use.
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
_MODEL_RE = re.compile(r"^(gemini|gemma)-[a-z0-9][a-z0-9.\-]*$")
_MODEL_BLOCKED_WORDS = ("pro", "ultra", "image", "imagen", "veo", "lyria", "tts", "live", "embedding",
                        "robotics", "omni", "audio", "video")


def validate_gemini_model(name: str) -> str:
    """Accept only ordinary text-model names; refuse families reported as paid or non-text."""
    lowered = name.strip().lower()
    parts = re.split(r"[.\-]", lowered)
    if not _MODEL_RE.match(lowered) or any(w in parts for w in _MODEL_BLOCKED_WORDS):
        raise ConfigError(
            f"GEMINI_MODEL={name!r} is refused. Use an ordinary text 'flash' or 'flash-lite' model "
            f"(for example {DEFAULT_GEMINI_MODEL}); Pro, image, video, music, audio and live models "
            f"may cost money or are not text models. Run: python -m docuauto gemini-models"
        )
    return lowered


DEFAULT_GEMINI_DAILY_LIMIT = 20   # OUR conservative cap; copy your real limit from Google AI Studio

# Phase 1 safety limits: keep the test small so it fits comfortably in the
# free GitHub Actions allowance.
MIN_DURATION_SECONDS = 5
MAX_DURATION_SECONDS = 120


@dataclass(frozen=True)
class Settings:
    output_dir: Path = Path("output")
    jobs_dir: Path = Path("jobs")
    state_dir: Path = Path("state")
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_daily_limit: int = DEFAULT_GEMINI_DAILY_LIMIT
    budget_mode: str = "free_only"  # the only supported mode: paid providers are blocked
    log_level: str = "INFO"
    video_width: int = 1280
    video_height: int = 720
    video_fps: int = 30
    sample_duration_seconds: int = 60
    ffmpeg_path: str = ""   # empty = find "ffmpeg" on the system PATH
    ffprobe_path: str = ""  # empty = find "ffprobe" on the system PATH
    font_path: str = ""     # empty = try common fonts, then Pillow's built-in


def parse_dotenv(text: str) -> Dict[str, str]:
    """Parse simple KEY=VALUE lines. Ignores blank lines and # comments."""
    values: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def load_dotenv_file(
    path: Union[str, Path], environ: Optional[MutableMapping[str, str]] = None
) -> int:
    """Copy values from a .env file into the environment.

    Existing environment variables are never overwritten. Returns how many
    values were added. A missing file is fine and returns 0.
    """
    target = os.environ if environ is None else environ
    file_path = Path(path)
    if not file_path.is_file():
        return 0
    added = 0
    for key, value in parse_dotenv(file_path.read_text(encoding="utf-8")).items():
        if key not in target:
            target[key] = value
            added += 1
    return added


def _get_int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(
            f"Setting {name} must be a whole number, but it is {raw!r}. "
            f"Example: {name}={default}"
        ) from None
    if not low <= value <= high:
        raise ConfigError(f"Setting {name} must be between {low} and {high}, but it is {value}.")
    return value


def load_settings(
    env: Optional[Mapping[str, str]] = None,
    dotenv_path: Optional[Union[str, Path]] = ".env",
) -> Settings:
    """Build Settings from the environment.

    Pass `env` (a dict) in tests to avoid touching the real environment.
    """
    if env is None:
        if dotenv_path:
            load_dotenv_file(dotenv_path)
        env = os.environ

    log_level = env.get("LOG_LEVEL", "INFO").strip().upper() or "INFO"
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigError(
            f"Setting LOG_LEVEL must be one of {', '.join(VALID_LOG_LEVELS)}, but it is {log_level!r}."
        )

    budget_mode = env.get("BUDGET_MODE", "").strip() or "free_only"
    if budget_mode != "free_only":
        raise ConfigError(
            f"BUDGET_MODE={budget_mode!r} is not supported. This project only runs in 'free_only' "
            f"mode, so no paid service can be used. Remove the setting or set BUDGET_MODE=free_only."
        )

    gemini_model = validate_gemini_model(env.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL)
    gemini_limit = _get_int(env, "GEMINI_DAILY_REQUEST_LIMIT", DEFAULT_GEMINI_DAILY_LIMIT, 1, 100000)

    width = _get_int(env, "VIDEO_WIDTH", 1280, 320, 3840)
    height = _get_int(env, "VIDEO_HEIGHT", 720, 180, 2160)
    if width % 2 or height % 2:
        raise ConfigError("VIDEO_WIDTH and VIDEO_HEIGHT must both be even numbers (video format requirement).")

    return Settings(
        output_dir=Path(env.get("OUTPUT_DIR", "").strip() or "output"),
        jobs_dir=Path(env.get("JOBS_DIR", "").strip() or "jobs"),
        state_dir=Path(env.get("STATE_DIR", "").strip() or "state"),
        gemini_model=gemini_model,
        gemini_daily_limit=gemini_limit,
        budget_mode=budget_mode,
        log_level=log_level,
        video_width=width,
        video_height=height,
        video_fps=_get_int(env, "VIDEO_FPS", 30, 10, 60),
        sample_duration_seconds=_get_int(
            env, "SAMPLE_DURATION_SECONDS", 60, MIN_DURATION_SECONDS, MAX_DURATION_SECONDS
        ),
        ffmpeg_path=env.get("FFMPEG_PATH", "").strip(),
        ffprobe_path=env.get("FFPROBE_PATH", "").strip(),
        font_path=env.get("FONT_PATH", "").strip(),
    )
