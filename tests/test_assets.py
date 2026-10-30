from docuauto.assets import Asset, AssetKind, summarize


def mk(kind):
    return Asset(kind, "p", "prov", "lic")


def test_still_images_are_never_called_video():
    assert mk(AssetKind.AI_IMAGE).is_moving is False
    assert "still with camera move" in mk(AssetKind.AI_IMAGE).honest_label()
    assert "still with camera move" in mk(AssetKind.ARCHIVAL_PHOTO).honest_label()
    assert mk(AssetKind.REAL_VIDEO_CLIP).honest_label() == "moving footage"
    assert mk(AssetKind.AI_VIDEO).is_moving is True


def test_summary_counts_and_placeholder_blocks_final():
    s = summarize([mk(AssetKind.REAL_VIDEO_CLIP), mk(AssetKind.AI_IMAGE), mk(AssetKind.ARCHIVAL_PHOTO)])
    assert (s["moving"], s["stills_with_camera_move"], s["can_be_final"]) == (1, 2, True)
    s = summarize([mk(AssetKind.PLACEHOLDER), mk(AssetKind.AI_IMAGE)])
    assert s["placeholders"] == 1 and s["can_be_final"] is False
    assert s["stills_with_camera_move"] == 1   # placeholders are not counted as real visuals


def test_to_dict_is_json_friendly():
    import json
    json.dumps(mk(AssetKind.AI_IMAGE).to_dict())
