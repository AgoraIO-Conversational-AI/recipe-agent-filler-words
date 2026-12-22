"""
Agent — Filler Words Recipe

High-level API for managing Agora Conversational AI Agents with latency
smoothing and graceful exit on the V3 Platform API. The pipeline is:

  DeepgramSTT(nova-3) → OpenAI (friendly assistant) → MiniMaxTTS

OpenAI is Agora-managed (keyless by default). OPENAI_API_KEY is optional for
static fillers and required for generated fillers. V3 generates fillers only when
the LLM key is a project secret reference, so in generated mode a raw key is
stored once in a project secret set (`fillerwords`, or FILLER_SECRET_SET_NAME)
and sent as `$secrets.<set>.openai_api_key`.

Features:
  - filler_words: static phrases, or LLM-generated phrases during latency gaps
  - lifecycle.graceful_stop: graceful exit before the agent leaves on stop
"""
import asyncio
import logging
import os
import re
from typing import Any, Dict, Optional

from agora_agent import AsyncAgora, V3ApiError
from agora_agent.agentkit import Agent as AgoraAgent
from agora_agent.agentkit import secret_ref
from agora_agent.agentkit.vendors import DeepgramSTT, MiniMaxTTS, OpenAI
from filler_config import build_filler_words, build_graceful_stop, resolve_filler_mode

logger = logging.getLogger("uvicorn.error")

AGENT_INSTRUCTIONS = (
    "You are a friendly, concise voice assistant. "
    "Keep replies to one or two sentences."
)
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1/chat/completions"

# Generated fillers need the LLM key as a project secret reference
# ($secrets.<set>.<key>). A raw OPENAI_API_KEY is stored here on first use.
SECRET_REF_PREFIX = "$secrets."
DEFAULT_GENERATED_KEY_SECRET_SET = "fillerwords"
GENERATED_KEY_SECRET_KEY = "openai_api_key"
# Secret set names: 1-64 letters, digits or underscores (same rule as secret_ref).
SECRET_SET_NAME_PATTERN = re.compile(r"[A-Za-z0-9_]{1,64}")


def resolve_secret_set_name() -> str:
    """Return the secret set for generated mode from FILLER_SECRET_SET_NAME."""
    name = (os.getenv("FILLER_SECRET_SET_NAME") or "").strip()
    if not name:
        return DEFAULT_GENERATED_KEY_SECRET_SET
    if not SECRET_SET_NAME_PATTERN.fullmatch(name):
        raise ValueError(
            "FILLER_SECRET_SET_NAME must be 1-64 letters, digits or underscores"
        )
    return name

# Limits of the v3 API for RTC sessions.
MAX_CHANNEL_NAME_BYTES = 64
MAX_RTC_UID = 2147483647

TURN_DETECTION = {
    "speech_threshold": 0.5,
    "start_of_speech": {
        "type": "vad",
        "interrupt_duration_ms": 160,
        "prefix_padding_ms": 300,
    },
    "end_of_speech": {"type": "vad", "silence_duration_ms": 480},
}


def validate_session_args(channel_name: str, agent_uid: int, user_uid: int) -> None:
    """Reject values the v3 API would refuse before calling it."""
    if not channel_name or not str(channel_name).strip():
        raise ValueError("channel_name is required and cannot be empty")
    if len(str(channel_name).encode("utf-8")) > MAX_CHANNEL_NAME_BYTES:
        raise ValueError(f"channel_name must be at most {MAX_CHANNEL_NAME_BYTES} bytes")
    if agent_uid <= 0:
        raise ValueError("agent_uid is required and cannot be empty")
    if user_uid <= 0:
        raise ValueError("user_uid is required and cannot be empty")
    if agent_uid > MAX_RTC_UID or user_uid > MAX_RTC_UID:
        raise ValueError(f"agent_uid and user_uid must be at most {MAX_RTC_UID}")


class Agent:
    """
    High-level wrapper for Agora Conversational AI Agent with filler-words and
    graceful-stop support.

    Uses the managed OpenAI vendor (Agora-managed, keyless) for conversation.
    Filler phrases are played during LLM latency so the experience feels natural.
    Static mode is the default and needs no keys. Generated mode asks Engine to
    write the fillers with the session LLM, which V3 only allows with a
    bring-your-own OPENAI_API_KEY sent as a project secret reference. FILLER_WORDS_MODE supplies the default when a
    start request omits the mode. lifecycle.graceful_stop lets the agent finish
    its goodbye before stopping.
    """

    def __init__(self):
        self.app_id = os.getenv("AGORA_APP_ID")
        self.app_certificate = os.getenv("AGORA_APP_CERTIFICATE")
        self.greeting = os.getenv(
            "AGENT_GREETING",
            "Hi! Ask me anything — you'll hear me think out loud while I work.",
        )

        # OpenAI is Agora-managed (keyless), like Deepgram/MiniMax. OPENAI_API_KEY is
        # optional for static fillers and required for generated fillers.
        self.openai_api_key = os.getenv("OPENAI_API_KEY")
        self.openai_base_url = os.getenv("OPENAI_BASE_URL")
        self.openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.tts_voice = os.getenv("TTS_VOICE", "English_captivating_female1")

        if not self.app_id or not self.app_certificate:
            raise ValueError("AGORA_APP_ID and AGORA_APP_CERTIFICATE are required")

        # Project secret set that holds a raw OPENAI_API_KEY in generated mode.
        self.secret_set_name = resolve_secret_set_name()

        self.client = AsyncAgora(
            app_id=self.app_id,
            app_certificate=self.app_certificate,
        )

        # Track active sessions by session ID
        self._sessions: Dict[str, Any] = {}
        # Secret reference for generated mode, set once the key is stored.
        self._generated_key_ref: Optional[str] = None
        self._generated_key_lock = asyncio.Lock()

    async def _generated_api_key(self) -> str:
        """Return the LLM key as a project secret reference for generated fillers.

        A `$secrets.<set>.<key>` value in OPENAI_API_KEY is used as is. A raw key
        is written to the project secret set `self.secret_set_name` (default
        `fillerwords`, set by FILLER_SECRET_SET_NAME) once per process, creating
        the set or replacing its `openai_api_key` value, and then referenced.
        The key value is never logged.
        """
        if self.openai_api_key.startswith(SECRET_REF_PREFIX):
            return self.openai_api_key
        async with self._generated_key_lock:
            if self._generated_key_ref is None:
                set_name = self.secret_set_name
                try:
                    await self.client.secrets.create(
                        name=set_name,
                        secrets={GENERATED_KEY_SECRET_KEY: self.openai_api_key},
                    )
                    logger.info(
                        "Stored OPENAI_API_KEY in new project secret set %r (key %r)",
                        set_name,
                        GENERATED_KEY_SECRET_KEY,
                    )
                except V3ApiError as exc:
                    if exc.status_code != 409:
                        raise
                    # The set already exists: replace the stored key value.
                    logger.warning(
                        "Project secret set %r already exists; replacing its %r value "
                        "with this backend's OPENAI_API_KEY. Every backend on this App "
                        "ID that references $secrets.%s.%s now uses this key. Set "
                        "FILLER_SECRET_SET_NAME to use a separate set.",
                        set_name,
                        GENERATED_KEY_SECRET_KEY,
                        set_name,
                        GENERATED_KEY_SECRET_KEY,
                    )
                    await self.client.secrets.set_key(
                        name=set_name,
                        key=GENERATED_KEY_SECRET_KEY,
                        value=self.openai_api_key,
                    )
                self._generated_key_ref = secret_ref(set_name, GENERATED_KEY_SECRET_KEY)
            return self._generated_key_ref

    def _llm(self, api_key: Optional[str] = None) -> OpenAI:
        # Without a key the LLM uses Agora-managed credentials. A BYO key needs the endpoint.
        api_key = api_key or self.openai_api_key
        byok = (
            {
                "api_key": api_key,
                "base_url": self.openai_base_url or DEFAULT_OPENAI_BASE_URL,
            }
            if api_key
            else {}
        )
        return OpenAI(
            model=self.openai_model,
            failure_message="Please wait a moment.",
            max_history=50,
            temperature=0.7,
            **byok,
        )

    def configuration(
        self, filler_words: Dict[str, Any], api_key: Optional[str] = None
    ) -> AgoraAgent:
        stt = DeepgramSTT(model="nova-3", language="en")
        tts = MiniMaxTTS(model="speech-2.6-turbo", voice_id=self.tts_voice)

        return (
            AgoraAgent(
                client=self.client,
                instructions=AGENT_INSTRUCTIONS,
                greeting=self.greeting,
                turn_detection=TURN_DETECTION,
                filler_words=filler_words,
            )
            .with_stt(stt)
            .with_llm(self._llm(api_key))
            .with_tts(tts)
        )

    async def start(
        self,
        channel_name: str,
        agent_uid: int,
        user_uid: int,
        filler_words_mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Start filler-words agent."""
        validate_session_args(channel_name, agent_uid, user_uid)

        mode = resolve_filler_mode(filler_words_mode)
        if mode == "generated" and not self.openai_api_key:
            raise ValueError(
                "Generated filler words need OPENAI_API_KEY: V3 generates them with "
                "a bring-your-own OpenAI LLM. Use static mode to run without a key."
            )

        # Static mode sends the key directly; generated mode needs a secret reference.
        api_key = await self._generated_api_key() if mode == "generated" else None
        filler_words = build_filler_words(mode)
        session = self.configuration(filler_words, api_key).create_async_session(
            channel=channel_name,
            agent_uid=str(agent_uid),
            remote_uids=[str(user_uid)],
            idle_timeout=30,
            max_duration=3600,  # hard stop after one hour (seconds)
            audio_scenario="chorus",  # web client → ultra-low-latency chorus profile
            graceful_stop=build_graceful_stop(),
        )

        logger.info(
            "Starting filler-words agent channel=%s agent_uid=%s user_uid=%s "
            "filler_mode=%s response_wait_ms=%s",
            channel_name,
            agent_uid,
            user_uid,
            filler_words["content"]["mode"],
            filler_words["trigger"]["response_wait_ms"],
        )

        try:
            # start() returns the session ID, which /stopAgent needs.
            agent_id = await session.start()
        except Exception:
            logger.exception(
                "Failed to start filler-words agent channel=%s agent_uid=%s user_uid=%s",
                channel_name,
                agent_uid,
                user_uid,
            )
            raise

        # Save session for later stop
        self._sessions[agent_id] = session

        logger.info(
            "Started filler-words agent agent_id=%s channel=%s",
            agent_id,
            channel_name,
        )

        return {
            "agent_id": agent_id,
            "channel_name": channel_name,
            "status": "started",
        }

    async def stop(self, agent_id: str) -> None:
        """Stop a session. Succeeds if it has already ended or is already stopping."""
        if not agent_id or not str(agent_id).strip():
            raise ValueError("agent_id is required and cannot be empty")

        session = self._sessions.pop(agent_id, None)
        try:
            if session:
                await session.stop()
            else:
                # Not started by this process, for example after a restart.
                await self.client.stop_agent(agent_id)
        except Exception:
            # The agent may still be running. Keep the session so the caller can retry.
            if session:
                self._sessions[agent_id] = session
            logger.exception("Failed to stop agent agent_id=%s", agent_id)
            raise

        logger.info("Stopped agent agent_id=%s", agent_id)
