import pytest

from docuauto.manifest import JobManifest
from docuauto.report import render_report


def test_manifest_records_success_and_is_saved(tmp_path):
    m = JobManifest(tmp_path, "job1")
    with m.step("one"):
        pass
    m.finish("succeeded")
    data = JobManifest.load(tmp_path / "job.json")
    assert data["status"] == "succeeded"
    assert data["steps"][0]["status"] == "ok"
    assert data["upload"]["status"] == "not_attempted"
    assert data["costs"]["paid_api_calls"] == 0
    assert not list(tmp_path.glob("*.tmp"))


def test_manifest_records_failure_and_reraises(tmp_path):
    m = JobManifest(tmp_path, "job2")
    with pytest.raises(ValueError):
        with m.step("boom"):
            raise ValueError("nope")
    data = JobManifest.load(tmp_path / "job.json")
    assert data["status"] == "failed"
    assert data["steps"][0]["status"] == "failed"
    assert data["errors"][0]["message"] == "nope"
    assert "FAILED" in render_report(data, None)
