"""Pure builders for Agora filler-words + graceful-stop config (V3 Platform API).

The generated filler provider is called by Agora Engine. This module only
builds the session payload and never makes an LLM request itself.
"""

import os

# Match Engine's default wait. A primary LLM response before this deadline wins.
FILLER_RESPONSE_WAIT_MS = 1500

# How long the agent may finish speaking after a stop request.
GRACEFUL_STOP_TIMEOUT_MS = 5000

FILLER_PHRASES = [
    "Let me think about that for a second.",
    "Good question - one moment.",
    "Hmm, let me check.",
    "Sure, give me just a sec.",
    "Right, let me look into that.",
]


DEFAULT_GENERATED_PROMPT = (
    "Generate one short conversational filler phrase based on the recent "
    "conversation context. Return only the filler phrase and do not answer the user's "
    "question. End the phrase with appropriate punctuation."
)

FILLER_MODES = ("static", "generated")


def _trigger() -> dict:
    return {"mode": "fixed_time", "response_wait_ms": FILLER_RESPONSE_WAIT_MS}


def build_static_filler_words() -> dict:
    return {
        "enabled": True,
        "trigger": _trigger(),
        "content": {
            "mode": "static",
            "phrases": list(FILLER_PHRASES),
            "selection_rule": "shuffle",
        },
    }


def build_generated_filler_words(
    *,
    prompt: str | None = None,
) -> dict:
    """Build generated fillers.

    On V3, Engine generates the fillers with the session's own LLM, which must
    be a bring-your-own OpenAI, Groq or xAI key on a /chat/completions URL.
    Agora-managed LLMs are not supported for generated fillers. When a phrase
    is not ready at the deadline, Engine falls back to static behaviour.
    """
    resolved_prompt = (prompt or DEFAULT_GENERATED_PROMPT).strip()
    return {
        "enabled": True,
        "trigger": _trigger(),
        "content": {
            "mode": "generated",
            "instructions": resolved_prompt,
            "fallback_strategy": "static",
        },
    }


def resolve_filler_mode(mode: str | None = None) -> str:
    """Return the requested mode, or FILLER_WORDS_MODE (default static)."""
    selected_mode = (mode or os.getenv("FILLER_WORDS_MODE", "static")).strip().lower()
    if selected_mode not in FILLER_MODES:
        raise ValueError("FILLER_WORDS_MODE must be 'static' or 'generated'")
    return selected_mode


def build_filler_words(mode: str | None = None) -> dict:
    """Build filler config, keeping static mode as the safe default."""
    if resolve_filler_mode(mode) == "static":
        return build_static_filler_words()
    return build_generated_filler_words()


def build_graceful_stop() -> dict:
    """V3 `lifecycle.graceful_stop`: let the agent finish its goodbye on stop."""
    return {"enabled": True, "timeout_ms": GRACEFUL_STOP_TIMEOUT_MS}
