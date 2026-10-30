import os
import subprocess
from pathlib import Path

import pytest

from conftest import needs_ffmpeg
from docuauto.config import load_settings
from docuauto.errors import FFmpegError, ToolNotFoundError
from docuauto.ffmpeg_utils import capabilities, find_tool, run_ffmpeg
from docuauto.sample_video import create_sample_video
from docuauto.verify import verify_video


def test_missing_tool_gives_friendly_error():
    with pytest.raises(ToolNotFoundError, match="not installed"):
        find_tool("definitely-not-a-real-program-xyz")
    with pytest.raises(ToolNotFoundError, match="does not exist"):
        find_tool("ffmpeg", "/no/such/ffmpeg")


@needs_ffmpeg
def test_ffmpeg_failure_is_reported_clearly(tmp_path):
    with pytest.raises(FFmpegError) as info:
        run_ffmpeg(find_tool("ffmpeg"), ["-i", str(tmp_path / "missing.mp4"), str(tmp_path / "o.mp4")])
    assert "FFmpeg said" in str(info.value)


@needs_ffmpeg
def test_required_encoders_available():
    caps = capabilities(find_tool("ffmpeg"))
    assert caps["libx264"] and caps["aac"]


@needs_ffmpeg
def test_verify_detects_a_bad_video(tmp_path):
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    silent = tmp_path / "silent.mp4"
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "color=c=black:s=320x240:d=3",
         "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
         "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(silent)],
        check=True)
    result = verify_video(ffprobe, ffmpeg, silent, expected_seconds=3)
    failed = {c.name for c in result.checks if not c.passed}
    assert failed == {"Sound is audible (not silent)"}
    wrong_len = verify_video(ffprobe, ffmpeg, silent, expected_seconds=60)
    assert not wrong_len.passed
    missing = verify_video(ffprobe, ffmpeg, tmp_path / "nope.mp4", expected_seconds=3)
    assert not missing.passed


@needs_ffmpeg
def test_short_end_to_end_sample_with_relative_output_dir(tmp_path, monkeypatch):
    """Regression: a RELATIVE output folder once broke the final assembly step."""
    monkeypatch.chdir(tmp_path)
    settings = load_settings(env={"OUTPUT_DIR": "rel_out", "VIDEO_WIDTH": "640",
                                  "VIDEO_HEIGHT": "360", "VIDEO_FPS": "15"}, dotenv_path=None)
    job = create_sample_video(settings, duration_seconds=10)
    assert (job / "sample_video.mp4").stat().st_size > 0
    assert (job / "captions.srt").is_file() and (job / "report.md").is_file()
    assert not (job / "work").exists()  # temp files cleaned up
    import json
    data = json.loads((job / "job.json").read_text())
    assert data["status"] == "succeeded"
    assert data["upload"]["status"] == "not_attempted"
    assert data["outputs"]["verification"]["passed"] is True
    # two runs never overwrite each other
    job2 = create_sample_video(settings, duration_seconds=5)
    assert job2 != job and job.exists()
