"""Offline tests for the HTTP side of the model: retries and broken replies.

`urlopen` is replaced by a fake that plays a script of outcomes, one per
request: a reply body, or an exception to raise. Nothing reaches the network,
and `sleep` is replaced too, so a retry never really waits.
"""

from __future__ import annotations

import email.message
import http.client
import io
import json
import urllib.error
import urllib.request

import pytest

from nono.model import ModelError, OpenAICompatModel

REPLY = json.dumps({"choices": [{"message": {"content": "hello"}}]}).encode()
STREAM = [b'data: {"choices": [{"delta": {"content": "hel"}}]}\n',
          b'data: {"choices": [{"delta": {"content": "lo"}}]}\n',
          b"data: [DONE]\n"]


class FakeResponse:
    def __init__(self, body: bytes | list[bytes], fail_after: int | None = None):
        self.lines = body if isinstance(body, list) else [body]
        self.fail_after = fail_after

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return b"".join(self.lines)

    def __iter__(self):
        for number, line in enumerate(self.lines):
            if self.fail_after is not None and number == self.fail_after:
                raise http.client.IncompleteRead(b"")
            yield line


def http_error(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("http://x", code, "status", headers, io.BytesIO(b"busy"))


@pytest.fixture
def network(monkeypatch):
    """Returns a function that sets the script of outcomes, and the list of
    waits the model asked for."""
    script: list = []
    waits: list[float] = []

    def fake_urlopen(request, timeout=None):
        outcome = script.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    def play(*outcomes):
        script[:] = outcomes
        model = OpenAICompatModel("http://x", "key", "m", sleep=waits.append)
        return model, waits

    return play


def test_a_busy_service_is_tried_again_after_a_growing_wait(network):
    model, waits = network(http_error(429), http_error(503), FakeResponse(REPLY))
    assert model.complete([], []).text == "hello"
    assert waits == [1.0, 2.0]


def test_the_wait_a_service_asks_for_is_respected(network):
    model, waits = network(http_error(429, retry_after="7"), FakeResponse(REPLY))
    assert model.complete([], []).text == "hello"
    assert waits == [7.0]


def test_after_the_last_try_the_error_says_how_many_there_were(network):
    model, waits = network(*[http_error(500) for _ in range(4)])
    with pytest.raises(ModelError, match=r"HTTP 500: busy \(gave up after 4 tries\)"):
        model.complete([], [])
    assert waits == [1.0, 2.0, 4.0]


def test_a_refused_request_is_not_tried_again(network):
    model, waits = network(http_error(401))
    with pytest.raises(ModelError, match="HTTP 401"):
        model.complete([], [])
    assert waits == []


def test_a_dropped_connection_is_tried_again(network):
    model, waits = network(urllib.error.URLError("connection reset"), FakeResponse(REPLY))
    assert model.complete([], []).text == "hello"


def test_a_reply_cut_off_halfway_is_an_error_not_a_crash(network):
    model, _ = network(*[http.client.IncompleteRead(b"") for _ in range(4)])
    with pytest.raises(ModelError, match="Could not reach the model service"):
        model.complete([], [])


def test_a_reply_that_is_not_json_is_an_error_not_a_crash(network):
    model, waits = network(FakeResponse(b"<html>502 Bad Gateway</html>"))
    with pytest.raises(ModelError, match="not JSON: <html>502 Bad Gateway</html>"):
        model.complete([], [])
    assert waits == []


def test_a_stream_that_drops_before_any_text_is_tried_again(network):
    model, _ = network(FakeResponse(STREAM, fail_after=0), FakeResponse(STREAM))
    pieces: list[str] = []
    assert model.complete([], [], on_text=pieces.append).text == "hello"
    assert pieces == ["hel", "lo"]


def test_a_stream_that_drops_after_text_was_shown_is_not_tried_again(network):
    model, waits = network(FakeResponse(STREAM, fail_after=1), FakeResponse(STREAM))
    pieces: list[str] = []
    with pytest.raises(ModelError, match=r"gave up after 1 try"):
        model.complete([], [], on_text=pieces.append)
    assert pieces == ["hel"]       # shown once, never repeated
    assert waits == []


def test_a_reply_that_takes_too_long_is_reported_and_not_tried_again(network):
    model, waits = network(TimeoutError("timed out"), FakeResponse(REPLY))
    with pytest.raises(ModelError, match="did not answer within 120 seconds"):
        model.complete([], [])
    assert waits == []
