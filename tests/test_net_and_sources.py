import io
import json
import urllib.error

import pytest

from docuauto import net
from docuauto.errors import NetworkError
from docuauto.providers.local_files import LocalFilesSource
from docuauto.providers.wikipedia import WikipediaSource


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_only_https_is_allowed():
    with pytest.raises(NetworkError, match="https"):
        net.http_json("http://example.org/x")
    with pytest.raises(NetworkError, match="https"):
        net.http_json("file:///etc/passwd")


def test_success_error_and_garbage_replies(monkeypatch):
    sent = {}

    def fake_urlopen(req, timeout):
        sent["req"] = req
        return FakeResponse(b'{"ok": true}')
    monkeypatch.setattr(net.urllib.request, "urlopen", fake_urlopen)
    assert net.http_json("https://example.org/x", method="POST", body={"a": 1}, headers={"x-goog-api-key": "K"}) == {"ok": True}
    assert sent["req"].get_header("X-goog-api-key") == "K" and sent["req"].data == b'{"a": 1}'
    assert "DocumentaryAutomation" in sent["req"].get_header("User-agent")

    def http_error(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {}, io.BytesIO(b"quota"))
    monkeypatch.setattr(net.urllib.request, "urlopen", http_error)
    with pytest.raises(NetworkError) as e:
        net.http_json("https://example.org/x")
    assert e.value.status == 429

    monkeypatch.setattr(net.urllib.request, "urlopen", lambda r, timeout: FakeResponse(b"<html>"))
    with pytest.raises(NetworkError, match="not valid JSON"):
        net.http_json("https://example.org/x")
    monkeypatch.setattr(net.urllib.request, "urlopen", lambda r, timeout: FakeResponse(b"x" * (net.MAX_RESPONSE_BYTES + 5)))
    with pytest.raises(NetworkError, match="large"):
        net.http_json("https://example.org/x")

    def offline(req, timeout):
        raise urllib.error.URLError("no route")
    monkeypatch.setattr(net.urllib.request, "urlopen", offline)
    with pytest.raises(NetworkError, match="Could not reach"):
        net.http_json("https://example.org/x")


def test_wikipedia_source_filters_and_builds_urls():
    long_text = "Real article text. " * 40

    def http(url, **kw):
        if "list=search" in url:
            return {"query": {"search": [{"title": "Real Page"}, {"title": "Tiny"}, {"title": "Name (disambiguation)"}, {"title": ""}]}}
        pages = {"Real Page": long_text, "Tiny": "short", "Name (disambiguation)": "X may refer to:" + " y" * 300}
        title = url.split("titles=")[1].split("&")[0].replace("+", " ").replace("%28", "(").replace("%29", ")")
        return {"query": {"pages": [{"extract": pages[title]}]}}
    docs = WikipediaSource(http).find("anything", limit=4)
    assert [d.title for d in docs] == ["Real Page"]
    assert docs[0].url == "https://en.wikipedia.org/wiki/Real_Page" and "CC BY-SA" in docs[0].license_note
    assert docs[0].kind == "encyclopedia" and docs[0].provider == "wikipedia"


def test_wikipedia_survives_one_bad_page():
    def http(url, **kw):
        if "list=search" in url:
            return {"query": {"search": [{"title": "Bad"}, {"title": "Good"}]}}
        if "titles=Bad" in url:
            raise NetworkError("boom")
        return {"query": {"pages": [{"extract": "Good text here. " * 40}]}}
    assert [d.title for d in WikipediaSource(http).find("t")] == ["Good"]


def test_local_files_parse_headers_and_skip_tiny_files(tmp_path):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "a.txt").write_text("TITLE: My Source\nURL: https://example.org/a\n\n" + "Body text. " * 40)
    (inputs / "b.md").write_text("No header here. " * 30)
    (inputs / "tiny.txt").write_text("too short")
    (inputs / "README.txt").write_text("help")
    docs = LocalFilesSource(inputs).find("t")
    by_title = {d.title: d for d in docs}
    assert set(by_title) == {"My Source", "b"} and by_title["My Source"].url == "https://example.org/a"
    assert by_title["My Source"].kind == "user_supplied" and by_title["b"].url == ""
    assert LocalFilesSource(tmp_path / "missing").find("t") == []


def test_a_new_jobs_own_readme_is_never_treated_as_a_source(tmp_path):
    """Regression: the help text placed in inputs/ was once ingested as evidence."""
    from docuauto.pipeline.job import PipelineJob
    job = PipelineJob.create(tmp_path, "Anything", "history", 5)
    assert (job.dir / "inputs" / "README.txt").is_file()
    assert LocalFilesSource(job.dir / "inputs").find("x") == []
