import pytest

from docuauto.config import load_settings, parse_dotenv, load_dotenv_file
from docuauto.errors import ConfigError


def test_defaults():
    s = load_settings(env={}, dotenv_path=None)
    assert (s.video_width, s.video_height, s.video_fps) == (1280, 720, 30)
    assert s.sample_duration_seconds == 60


def test_overrides_and_validation():
    s = load_settings(env={"VIDEO_FPS": "24", "LOG_LEVEL": "debug"}, dotenv_path=None)
    assert s.video_fps == 24 and s.log_level == "DEBUG"
    with pytest.raises(ConfigError, match="whole number"):
        load_settings(env={"VIDEO_FPS": "fast"}, dotenv_path=None)
    with pytest.raises(ConfigError, match="between"):
        load_settings(env={"SAMPLE_DURATION_SECONDS": "9999"}, dotenv_path=None)
    with pytest.raises(ConfigError, match="even"):
        load_settings(env={"VIDEO_WIDTH": "1281"}, dotenv_path=None)
    with pytest.raises(ConfigError, match="LOG_LEVEL"):
        load_settings(env={"LOG_LEVEL": "LOUD"}, dotenv_path=None)


def test_dotenv_parsing_and_precedence(tmp_path):
    text = "# comment\nA=1\nexport B='two'\n\nC = \"three\"\nbad line\n"
    assert parse_dotenv(text) == {"A": "1", "B": "two", "C": "three"}
    f = tmp_path / ".env"
    f.write_text("A=from-file\nNEW=x\n")
    env = {"A": "from-env"}
    assert load_dotenv_file(f, env) == 1
    assert env == {"A": "from-env", "NEW": "x"}
    assert load_dotenv_file(tmp_path / "missing.env", env) == 0


def test_env_example_has_no_real_looking_secrets():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / ".env.example").read_text()
    for line in text.splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if any(h in name for h in ("KEY", "TOKEN", "SECRET", "PASSWORD")):
            assert value == "", f"{name} must be blank in .env.example"


def test_gemini_settings_defaults_and_overrides():
    s = load_settings(env={}, dotenv_path=None)
    assert s.gemini_model == "gemini-2.5-flash" and s.gemini_daily_limit == 20 and str(s.state_dir) == "state"
    s = load_settings(env={"GEMINI_MODEL": "Gemini-2.5-Flash-Lite", "GEMINI_DAILY_REQUEST_LIMIT": "5", "STATE_DIR": "st"},
                      dotenv_path=None)
    assert (s.gemini_model, s.gemini_daily_limit, str(s.state_dir)) == ("gemini-2.5-flash-lite", 5, "st")
    with pytest.raises(ConfigError, match="refused"):
        load_settings(env={"GEMINI_MODEL": "gemini-2.5-pro"}, dotenv_path=None)
    with pytest.raises(ConfigError, match="between"):
        load_settings(env={"GEMINI_DAILY_REQUEST_LIMIT": "0"}, dotenv_path=None)
