# Architecture — Filler Words Recipe

Two processes. The browser talks only to Next.js `/api/*`, which rewrites to the
agent backend. The agent backend owns Agora tokens and agent lifecycle. OpenAI is
Agora-managed (keyless) — no separate LLM service is needed.

## Request flow

```
Browser
  │  GET /api/filler_config         → initial mode from FILLER_WORDS_MODE
  │  GET /api/get_config            → token + channel/UIDs
  │  POST /api/startAgent           → start session with fillerWordsMode
  ▼
Next.js  (rewrites /api/* → AGENT_BACKEND_URL)
  ▼
Agent backend (server/, :8000)
  │  starts a V3 session: instructions=[friendly assistant], OpenAI(model=OPENAI_MODEL)
  │  filler_words: static or generated phrase during LLM latency
  │  lifecycle.graceful_stop: graceful exit on stop (enabled=true, timeout_ms=5000)
  ▼
Agora ConvoAI Cloud
  │  user speech → Deepgram STT (managed, nova-3)
  │  text → OpenAI assistant (Agora-managed, keyless, model=OPENAI_MODEL)
  │         [filler phrase plays while LLM generates]
  │  response → MiniMax TTS (managed)
  ▼
User hears the agent; RTM transcript + metrics → web UI
```

`POST /api/stopAgent { agentId }` ends the session. With `lifecycle.graceful_stop`
the agent gets up to 5 s to finish speaking before leaving the channel.

## Why no llm/ service

This recipe uses the **managed OpenAI vendor**
(`agora_agent.agentkit.vendors.OpenAI`). Agora holds the OpenAI API key on its
cloud; static mode is zero-key. An `OPENAI_API_KEY` env var switches the LLM to
your own account, and generated fillers require it.

This means:
- No `llm/` service to expose publicly.
- No tunnel (ngrok) is required for either filler mode.
- The only required credentials are `AGORA_APP_ID` + `AGORA_APP_CERTIFICATE`.

Generated mode is the exception: on V3, Engine generates fillers with the
session's own LLM, and only a bring-your-own OpenAI, Groq or xAI LLM on a
`/chat/completions` URL may do that. Without `OPENAI_API_KEY` the backend
returns HTTP 400 for generated mode instead of starting a session.

## Filler words

`server/src/filler_config.py` contains pure builder functions:

- `build_filler_words(mode)` — returns the `filler_words` dict passed to
  `AgoraAgent(...)`. The web UI initializes its selector from `/filler_config`,
  which resolves `FILLER_WORDS_MODE` (default `static`), then lets the user select
  `static` or `generated` per conversation. It sends the selection as
  `fillerWordsMode` in `/startAgent`. When omitted, the backend uses the same
  environment default. Generated mode sends `content: {mode: "generated",
  instructions, fallback_strategy: "static"}`. Both modes
  explicitly use `FILLER_RESPONSE_WAIT_MS = 1500`, matching the Engine default.
  A primary LLM response before the deadline cancels the filler. Generated mode
  starts filler generation in parallel with the primary LLM; at the deadline it
  plays a ready generated phrase or the static fallback and cancels any pending
  generation.
- `build_generated_filler_words()` — the generated content with the built-in
  prompt. The V2 `context_message_limit` and `history_character_limit` settings
  don't exist on V3.
- `build_graceful_stop()` — returns `{"enabled": True, "timeout_ms": 5000}`, sent
  as the session's `lifecycle.graceful_stop` (V2 `farewell_config`). The agent
  gets a 5-second window to finish speaking before leaving the channel.

Legacy `FILLER_LLM_*` environment variables are ignored.

| V2 field | V3 field |
| --- | --- |
| `filler_words.enable` | `filler_words.enabled` |
| `trigger.fixed_time_config.response_wait_ms` | `trigger: {mode: "fixed_time", response_wait_ms}` |
| `content.static_config.{phrases, selection_rule}` | `content: {mode: "static", phrases, selection_rule}` |
| `content.generated_config.{prompt, fallback_strategy}` | `content: {mode: "generated", instructions, fallback_strategy}` |
| `parameters.farewell_config` | `lifecycle.graceful_stop: {enabled, timeout_ms}` |

## Generated filler verification

Set `OPENAI_API_KEY`, select **Generated** in the web UI and start a
conversation. The backend stores a raw key in the project secret set
`fillerwords` and sends `$secrets.fillerwords.openai_api_key`, because V3
generates fillers only with a secret-referenced BYO key. API callers can send `fillerWordsMode` or use the
`FILLER_WORDS_MODE=generated` backend default. No custom endpoint is required.

## API (agent backend, port 8000)

| Endpoint | Method | Description |
| --- | --- | --- |
| `/filler_config` | GET | Default filler mode from the backend environment; no token or session |
| `/get_config` | GET | Token + channel/UID config |
| `/startAgent` | POST | Start the filler-words agent session |
| `/stopAgent` | POST | Stop the agent by `agent_id` |

The browser calls these as `/api/*`; Next rewrites them to `AGENT_BACKEND_URL`.

## Auth

- Browser → agent backend: none (local dev).
- Agent backend → Agora cloud: Token007, generated from `AGORA_APP_ID` +
  `AGORA_APP_CERTIFICATE`.
- Agora cloud → OpenAI: Agora-managed key (transparent to this recipe).
  Optionally overridden by `OPENAI_API_KEY` if provided.
