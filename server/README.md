# Agora Agent Backend — Filler Words Recipe

FastAPI service that owns Agora token generation and agent session lifecycle for
the filler words recipe. It is the service the web client reaches through the
Next.js `/api/*` rewrite proxy (port 8000).

## What this service does

Runs the assistant pipeline on the V3 Platform API (`agora-agents==3.0.0b1`)
using only Agora-managed vendors in static mode — **zero-key**:

**Pipeline:** `DeepgramSTT(nova-3)` → `OpenAI` (friendly assistant) → `MiniMaxTTS`

The `OpenAI` vendor is Agora-managed (keyless by default). There is **no
separate `llm/` service** in this recipe.

### filler_words

The builder in `server/src/filler_config.py` is passed to `AgoraAgent` as
`filler_words`. Static mode (the default) plays a randomly selected phrase from
the built-in list while the LLM is generating a response. Choose **Generated**
in the web UI or send `"fillerWordsMode": "generated"` to `/startAgent` to use
generated fillers. Engine generates them with the session's LLM, in parallel
with the main answer, and falls back to static behaviour if generation is not
ready, fails, or returns empty text. On V3 this needs a bring-your-own
`OPENAI_API_KEY`; without it, generated mode returns HTTP 400.

V3 accepts generated fillers only when the LLM key is a project secret
reference (`$secrets.<set>.<key>`). In generated mode the backend stores a raw
`OPENAI_API_KEY` once per process in a project secret set (key
`openai_api_key`) and sends `$secrets.<set>.openai_api_key`. The set is
`fillerwords` unless `FILLER_SECRET_SET_NAME` names another one (1-64 letters,
digits or underscores; an invalid name stops the agent from starting). If
`OPENAI_API_KEY` is already a `$secrets.` reference, it is sent as is and nothing
is stored. Static mode sends the key directly.

Secret sets belong to the project (App ID), not to one backend. If the set
already exists, the backend replaces its `openai_api_key` value and logs a
warning naming the set; the key value is never logged. Every backend on the same
App ID that uses that set then sends the last stored key. Give each developer or
environment its own `FILLER_SECRET_SET_NAME`, or set `OPENAI_API_KEY` to a
`$secrets.` reference you manage yourself. To remove a stored key, delete the
secret set in Agora Console or with the SDK's `client.secrets.delete`.

`FILLER_WORDS_MODE` supplies the initial web selection and the mode for requests
that omit `fillerWordsMode`; it defaults to `static`. The web app reads the
default through `/filler_config` before enabling its mode selector. Each start
request's selection takes precedence without affecting other sessions. Restart
the backend and refresh the page after changing this environment variable.

### lifecycle.graceful_stop

`build_graceful_stop()` is passed to the session as `graceful_stop` and sent as
`lifecycle.graceful_stop` (the V2 `farewell_config`). When the session is
stopped, the agent gets up to `timeout_ms` (5000 ms) to finish speaking before
leaving the channel.

## Run

Use the repo-root `README.md` for the full local flow (`bun run dev`). To work on
this module directly:

The root commands below select the correct virtualenv interpreter on macOS,
Linux, and Windows, so activation is not required:

```shell
bun run setup:server
bun run backend
```

## Environment

`server/.env.example` is the template. Required:

- `AGORA_APP_ID` — Agora project App ID.
- `AGORA_APP_CERTIFICATE` — Agora project App Certificate.

Optional:

| Variable | Default | Notes |
| --- | :---: | --- |
| `OPENAI_MODEL` | `gpt-4o-mini` | OpenAI model for the assistant |
| `OPENAI_API_KEY` | — | Not needed for static mode (Agora-managed, keyless). **Required for generated mode**, as a raw key (stored in the `fillerwords` project secret set) or a `$secrets.<set>.<key>` reference. |
| `OPENAI_BASE_URL` | OpenAI chat completions | BYO URL, used only with `OPENAI_API_KEY` |
| `FILLER_WORDS_MODE` | `static` | Initial web selection and default when a start request omits `fillerWordsMode`; `static` or `generated`. |
| `TTS_VOICE` | `English_captivating_female1` | MiniMax TTS voice |
| `AGENT_GREETING` | built-in | Optional opening line override |

Generated mode uses the built-in prompt and the session's BYO LLM. Legacy
`FILLER_LLM_*` variables are ignored and can be removed.
Both modes use a 1500 ms response-wait trigger, matching the Engine default and
configured by `FILLER_RESPONSE_WAIT_MS` in `src/filler_config.py`. If the primary
LLM responds before the deadline, no filler plays. In Generated mode, generation
runs in parallel with the primary LLM; if no generated phrase is ready at the
deadline, Engine plays a static fallback and cancels the pending generation.
A shorter wait makes static fallback more likely.

Startup logs include the selected mode and threshold. Restart the backend and
start a new conversation after changes. No custom endpoint or public tunnel is
required.

`/get_config` returns a one-hour RTC + RTM client token (it cannot call the
Conversational AI REST API). Channel names are limited to 64 UTF-8 bytes and
UIDs to 2147483647. `/startAgent` still accepts a legacy
`parameters.output_audio_codec` and ignores it; V3 has no such setting.

## API

- `GET /filler_config` — public defaults as `data.default_mode`; no token or
  session is created
- `GET /get_config` — token + channel/UID config
- `POST /startAgent` — start an agent session; optional `fillerWordsMode` accepts
  `static` or `generated` (invalid values return HTTP 422; generated without
  `OPENAI_API_KEY` returns HTTP 400)
- `POST /stopAgent` — stop an agent session

The repo-root `bun run verify:local:fastapi` exercises these routes through the
Next proxy using a fake agent (`scripts/run_fake_server.py`), so no live Agora
session is required.
