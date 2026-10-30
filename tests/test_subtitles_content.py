from docuauto.content import SCENES, SCENE_SECONDS, scenes_for_duration
from docuauto.subtitles import build_cues, format_timestamp, write_srt


def test_timestamp_format():
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(61.5) == "00:01:01,500"
    assert format_timestamp(3723.004) == "01:02:03,004"
    assert format_timestamp(-3) == "00:00:00,000"


def test_scene_count_matches_duration():
    assert len(scenes_for_duration(60)) == 12
    assert len(scenes_for_duration(5)) == 1
    assert len(scenes_for_duration(120)) == 24  # cycles through the 12 scenes
    assert len(SCENES) == 12


def test_cues_are_ordered_and_inside_their_scene():
    scenes = scenes_for_duration(30)
    cues = build_cues(scenes, SCENE_SECONDS)
    for i, c in enumerate(cues):
        assert i * SCENE_SECONDS < c.start < c.end < (i + 1) * SCENE_SECONDS
    assert all(a.end <= b.start for a, b in zip(cues, cues[1:]))


def test_srt_file(tmp_path):
    cues = build_cues(scenes_for_duration(10), SCENE_SECONDS)
    out = tmp_path / "c.srt"
    write_srt(cues, out)
    text = out.read_text(encoding="utf-8")
    assert text.startswith("1\n00:00:00,400 --> 00:00:04,600\n")
    assert "2\n00:00:05,400" in text


def test_sample_text_makes_no_factual_claims_marker():
    # Guard: the test content must stay self-describing sample text.
    assert any("sample" in s.narration.lower() or "test" in s.narration.lower() for s in SCENES)
