"""Transport contracts for the corrected frozen S5 route, without Provider calls."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
import requests


def _driver(monkeypatch, tmp_path):
    path = Path(__file__).parents[1] / "scripts/testing/run_p08_http_matrix.py"
    spec = importlib.util.spec_from_file_location("p08_compact_wait_driver", path)
    assert spec and spec.loader
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    monkeypatch.setattr(driver, "_HTTP_ORIGINALS_ROOT", tmp_path)
    monkeypatch.setattr(driver, "_STREAM_READ_TIMEOUT_SECONDS", 670)
    return driver


def _response(status, raw):
    response = requests.Response()
    response.status_code = status
    response._content = raw
    response.url = "http://127.0.0.1:1/api/compact"
    return response


def _originals(tmp_path):
    rows = [json.loads(line) for line in
            (tmp_path / "http-matrix.jsonl").read_text("utf-8").splitlines()]
    for row in rows:
        raw = (tmp_path / row["original"]).read_bytes()
        assert row["bytes"] == len(raw)
        assert row["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    return rows


def test_only_compact_inherits_frozen_read_wait(tmp_path, monkeypatch):
    driver = _driver(monkeypatch, tmp_path)
    calls = []
    raw = b'{"status":"completed","session_id":"owned_session"}\r\n'

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return _response(200, raw)

    monkeypatch.setattr(driver.requests, "request", request)
    normal = driver._json("GET", "http://127.0.0.1:1/api/state")
    compact = driver._compact_context("http://127.0.0.1:1", "owned_session")
    assert normal == compact == json.loads(raw)
    assert calls == [
        ("GET", "http://127.0.0.1:1/api/state", {"timeout": 30}),
        ("POST", "http://127.0.0.1:1/api/compact",
         {"timeout": (30, 670), "json": {"session_id": "owned_session"}}),
    ]
    rows = _originals(tmp_path)
    assert [(r["method"], r["path"], r["status_code"]) for r in rows] == [
        ("GET", "/api/state", 200), ("POST", "/api/compact", 200)]
    assert all((tmp_path / r["original"]).read_bytes() == raw for r in rows)


@pytest.mark.parametrize("status,raw,error", [
    (500, b"original compact failure\r\n\xff", requests.HTTPError),
    (200, b"not JSON\r\n", requests.exceptions.JSONDecodeError),
])
def test_compact_failure_preserves_entity_and_propagates_once(
        tmp_path, monkeypatch, status, raw, error):
    driver = _driver(monkeypatch, tmp_path)
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return _response(status, raw)

    monkeypatch.setattr(driver.requests, "request", request)
    with pytest.raises(error):
        driver._compact_context("http://127.0.0.1:1", "owned_session")
    assert len(calls) == 1 and calls[0][2]["timeout"] == (30, 670)
    rows = _originals(tmp_path)
    assert len(rows) == 1 and rows[0]["status_code"] == status
    assert rows[0]["method"] == "POST" and rows[0]["path"] == "/api/compact"
    assert (tmp_path / rows[0]["original"]).read_bytes() == raw


def test_compact_timeout_is_not_retried_or_fabricated(tmp_path, monkeypatch):
    driver = _driver(monkeypatch, tmp_path)
    calls = []
    failure = requests.ReadTimeout("original compact read timeout")

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        raise failure

    monkeypatch.setattr(driver.requests, "request", request)
    with pytest.raises(requests.ReadTimeout) as caught:
        driver._compact_context("http://127.0.0.1:1", "owned_session")
    assert caught.value is failure
    assert calls == [("POST", "http://127.0.0.1:1/api/compact",
                      {"timeout": (30, 670), "json": {"session_id": "owned_session"}})]
    assert not (tmp_path / "http-matrix.jsonl").exists()
    assert not (tmp_path / "http-originals").exists()
