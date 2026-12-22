import os, sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import filler_config as fc  # noqa: E402


def test_filler_words_payload_static_with_phrases(monkeypatch):
    monkeypatch.delenv("FILLER_WORDS_MODE", raising=False)
    payload = fc.build_filler_words()
    assert payload["enabled"] is True
    assert payload["content"]["mode"] == "static"
    assert len(payload["content"]["phrases"]) >= 3
    assert payload["content"]["selection_rule"] in ("shuffle", "round_robin")


def test_filler_words_payload_generated_with_static_fallback(monkeypatch):
    monkeypatch.setenv("FILLER_WORDS_MODE", "generated")

    content = fc.build_filler_words()["content"]

    assert content == {
        "mode": "generated",
        "instructions": fc.DEFAULT_GENERATED_PROMPT,
        "fallback_strategy": "static",
    }


@pytest.mark.parametrize("mode", ["static", "generated"])
def test_both_filler_modes_use_default_wait_threshold(mode):
    payload = fc.build_filler_words(mode)

    assert payload["trigger"] == {"mode": "fixed_time", "response_wait_ms": 1500}


def test_generated_filler_prompt_is_not_configured_from_environment(monkeypatch):
    monkeypatch.setenv("FILLER_LLM_PROMPT", "temporary local prompt")

    content = fc.build_generated_filler_words()["content"]

    assert content["instructions"] == fc.DEFAULT_GENERATED_PROMPT


@pytest.mark.parametrize("mode", ["static", "generated"])
def test_v2_only_filler_fields_are_gone(mode):
    payload = fc.build_filler_words(mode)
    assert "enable" not in payload
    assert "fixed_time_config" not in payload["trigger"]
    assert {"static_config", "generated_config", "llm_provider"}.isdisjoint(payload["content"])


def test_filler_words_rejects_unknown_mode():
    with pytest.raises(ValueError, match="FILLER_WORDS_MODE"):
        fc.build_filler_words("unsupported")


def test_resolve_filler_mode_normalizes_environment(monkeypatch):
    monkeypatch.setenv("FILLER_WORDS_MODE", " GENERATED ")
    assert fc.resolve_filler_mode() == "generated"
    assert fc.resolve_filler_mode("static") == "static"


def test_graceful_stop_payload():
    assert fc.build_graceful_stop() == {"enabled": True, "timeout_ms": 5000}
