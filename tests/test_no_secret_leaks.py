"""The API key must never be written to disk, logs, errors or reports."""
import json

import pytest

import docuauto.cli as cli
from brain_fixtures import EXTRACT_REPLY, OUTLINE, FakeSource, beats_for
from docuauto.cli import main

KEY = "AIzaSy-SUPER-SECRET-KEY-0987654321"


def test_key_never_appears_in_any_job_file_or_output(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("GEMINI_API_KEY", KEY)

    def fake_http(url, **kw):                         # the REAL GeminiProvider runs; only the network is fake
        assert kw["headers"]["x-goog-api-key"] == KEY and KEY not in url
        prompt = kw["body"]["contents"][0]["parts"][0]["text"]
        task = prompt.split("]", 1)[0].replace("[TASK:", "")
        data = {"extract_claims": EXTRACT_REPLY, "outline": OUTLINE, "review_script": {"issues": []}}.get(task)
        if task == "write_section":
            data = beats_for(prompt.split('"', 1)[1].split('"', 1)[0])
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}, "finishReason": "STOP"}]}
    import docuauto.providers.gemini as gem
    monkeypatch.setattr(gem, "http_json", fake_http)
    monkeypatch.setattr(cli, "GeminiProvider", lambda model, limit: gem.GeminiProvider(model, limit, http=fake_http))
    monkeypatch.setattr(cli, "WikipediaSource", lambda: FakeSource())

    assert main(["new", "The Brightwater Light", "--minutes", "1"]) == 0
    name = next((tmp_path / "jobs").iterdir()).name
    assert main(["brain", name]) == 0
    assert main(["approve", name, "script_review"]) == 0
    streams = capsys.readouterr()
    assert KEY not in streams.out and KEY not in streams.err
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert files and all(KEY not in p.read_text(errors="replace") for p in files)
