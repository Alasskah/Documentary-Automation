"""Project-specific errors.

Every message is written for a non-programmer: it says what went wrong and,
where possible, what to do about it.
"""

from __future__ import annotations

from typing import Optional, Sequence


class DocuAutoError(Exception):
    """Base class for all expected, explainable errors."""


class ConfigError(DocuAutoError):
    """A setting is missing or has an invalid value."""


class ToolNotFoundError(DocuAutoError):
    """A required outside program (such as FFmpeg) is not installed."""


class FFmpegError(DocuAutoError):
    """FFmpeg or ffprobe ran but failed."""

    def __init__(
        self,
        message: str,
        command: Optional[Sequence[str]] = None,
        stderr_tail: str = "",
    ) -> None:
        super().__init__(message)
        self.command = list(command) if command else []
        self.stderr_tail = stderr_tail

    def __str__(self) -> str:  # include the useful part of FFmpeg's complaint
        base = super().__str__()
        if self.stderr_tail:
            return f"{base}\nFFmpeg said:\n{self.stderr_tail}"
        return base


class VerificationError(DocuAutoError):
    """The finished video did not pass the automatic checks."""
