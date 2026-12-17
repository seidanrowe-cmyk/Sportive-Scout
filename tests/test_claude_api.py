"""The Claude close-look client, tested with a stand-in for the API (no network, no cost)."""
from types import SimpleNamespace

import pytest

from src import claude_api


def _response(text="", stop_reason="end_turn", cache_read=0, cache_write=0):
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)] if text else [],
        usage=SimpleNamespace(input_tokens=1000, output_tokens=500,
                              cache_read_input_tokens=cache_read,
                              cache_creation_input_tokens=cache_write))


class FakeStream:
    def __init__(self, response, calls, kwargs):
        self.response, self.calls, self.kwargs = response, calls, kwargs

    def __enter__(self):
        self.calls.append(self.kwargs)
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.response


def make_api(responses):
    api = claude_api.ApiAnalyzer.__new__(claude_api.ApiAnalyzer)
    api.anthropic = pytest.importorskip("anthropic")
    api.model = claude_api.MODEL
    api.usage = {"input_tokens": 0, "output_tokens": 0,
                 "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    api.declined = api.unreadable = 0
    api.calls = []
    queue = list(responses)
    api.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
        stream=lambda **kw: FakeStream(queue.pop(0), api.calls, kw))))
    return api


BATCH = {"grids": []}


def test_refusal_skips_the_moment_instead_of_failing(monkeypatch):
    monkeypatch.setattr(claude_api, "game_context", lambda game, batch: "context")
    api = make_api([_response(stop_reason="refusal")])
    assert api.analyze_batch({}, 2, BATCH) == []
    assert api.declined == 1 and api.unreadable == 0


def test_unreadable_answer_is_counted(monkeypatch):
    monkeypatch.setattr(claude_api, "game_context", lambda game, batch: "context")
    api = make_api([_response(text='{"entries": [ cut off')])
    assert api.analyze_batch({}, 2, BATCH) == []
    assert api.unreadable == 1


def test_instructions_are_cached_and_fallbacks_kept(monkeypatch):
    monkeypatch.setattr(claude_api, "game_context", lambda game, batch: "context")
    api = make_api([_response(text='{"entries": []}')])
    api.analyze_batch({}, 2, BATCH)
    sent = api.calls[0]
    assert sent["model"] == "claude-opus-5-5"
    assert sent["fallbacks"] == "default"
    assert sent["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert sent["system"][0]["text"] == claude_api.INSTRUCTIONS


def test_spent_counts_cached_reads_at_a_tenth(monkeypatch):
    monkeypatch.setattr(claude_api, "game_context", lambda game, batch: "context")
    api = make_api([_response(text="{}", cache_read=10_000)])
    api.analyze_batch({}, 2, BATCH)
    plain = 1000 / 1e6 * claude_api.PRICE_IN_PER_M + 500 / 1e6 * claude_api.PRICE_OUT_PER_M
    cached = 10_000 / 1e6 * claude_api.PRICE_IN_PER_M * 0.10
    assert api.spent() == pytest.approx(plain + cached)
