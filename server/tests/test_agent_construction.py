"""Construction smoke: the real AgoraAgent is built and a session is created (SDK session faked).

Closes the gap where the rest of the suite stubs the whole Agent (FakeAgent) and never
exercises AgoraAgent construction — the path the V3 Platform API migration changed.
"""
import asyncio
import sys

import pytest


def _fresh_agent_module():
    sys.modules.pop("agent", None)
    import agent
    return agent


def _capture_session(monkeypatch, captured, agent_id="test-agent-id"):
    class FakeSession:
        async def start(self):
            return agent_id

        async def stop(self):
            captured["stopped"] = True

    def fake_create_async_session(self, **kwargs):
        captured.update(kwargs)
        captured["filler_words"] = self.filler_words
        return FakeSession()

    from agora_agent.agentkit import Agent as AgoraAgent
    monkeypatch.setattr(AgoraAgent, "create_async_session", fake_create_async_session)


def test_start_constructs_real_agent_and_returns_shape(fake_env, monkeypatch):
    agent = _fresh_agent_module()
    monkeypatch.setenv("FILLER_WORDS_MODE", "static")
    captured = {}
    _capture_session(monkeypatch, captured)

    instance = agent.Agent()
    result = asyncio.run(instance.start(channel_name="ch", agent_uid=111, user_uid=222))

    assert result["agent_id"] == "test-agent-id"
    assert result["channel_name"] == "ch"
    assert result["status"] == "started"
    assert captured["channel"] == "ch"
    assert captured["remote_uids"] == ["222"]
    assert captured["graceful_stop"] == {"enabled": True, "timeout_ms": 5000}
    assert captured["filler_words"]["content"]["mode"] == "static"


@pytest.mark.parametrize(("default_mode", "requested_mode", "expected_mode"), [
    ("static", "generated", "generated"),
    ("generated", "static", "static"),
    ("generated", None, "generated"),
    ("static", None, "static"),
])
def test_start_passes_session_filler_mode_to_engine(
    fake_env, monkeypatch, default_mode, requested_mode, expected_mode,
):
    monkeypatch.setenv("FILLER_WORDS_MODE", default_mode)
    # Generated fillers need a bring-your-own LLM key on V3, as a secret reference.
    monkeypatch.setenv("OPENAI_API_KEY", "$secrets.mykeys.openai_api_key")
    agent = _fresh_agent_module()
    captured = {}
    _capture_session(monkeypatch, captured, "test-generated-agent-id")

    result = asyncio.run(agent.Agent().start(
        channel_name="ch", agent_uid=111, user_uid=222,
        filler_words_mode=requested_mode,
    ))

    assert result["agent_id"] == "test-generated-agent-id"
    assert captured["filler_words"]["content"]["mode"] == expected_mode


def test_generated_mode_without_key_is_rejected_before_starting(fake_env, monkeypatch):
    agent = _fresh_agent_module()
    captured = {}
    _capture_session(monkeypatch, captured)

    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        asyncio.run(agent.Agent().start(
            channel_name="ch", agent_uid=111, user_uid=222, filler_words_mode="generated",
        ))
    assert captured == {}
