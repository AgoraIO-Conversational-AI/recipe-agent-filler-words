# Agent Development Guide

For coding agents working in `recipe-agent-filler-words`. This repository is the
**filler words** recipe in the Agora Conversational AI recipes family.

## System shape

- **`server/`** — Python FastAPI agent backend (:8000). Owns Agora token
  generation and agent session lifecycle. Uses the managed `OpenAI` vendor
  (Agora-managed, keyless) for the assistant. SDK: `agora-agents==3.0.0b1`
  (`import agora_agent`), which calls the V3 Platform API
  (`https://agents.api.agora.io`). The V2 version lives on the `v2` branch.
- **`web/`** — Next.js 16 / React 19 / TypeScript frontend (:3000).
- Auth: Token007 from `AGORA_APP_ID` + `AGORA_APP_CERTIFICATE`.
- No `llm/` service — OpenAI is Agora-managed (zero-key in static mode).

## Pipeline

`DeepgramSTT(nova-3)` → `OpenAI` (friendly assistant) → `MiniMaxTTS`

With:
- `filler_words`: built-in static phrases by default, or generated phrases with static fallback
- `lifecycle.graceful_stop`: graceful exit before the agent leaves on stop

## Routing / ownership

- UI and RTC/RTM lifecycle live in `web/`.
- Browser-facing `/api/*` paths are Next rewrites (`web/next.config.ts`) to the
  agent backend; do not add `web/app/api/**/route.ts` for agent/token logic.
- Token generation and agent lifecycle live in `server/src/`.
- Filler-words and graceful-stop builders live in `server/src/filler_config.py`.

## Supported modes

- **Local:** `bun run dev` starts `server` (:8000) and `web` (:3000).
  The web app calls `/api/*`; Next rewrites to
  `AGENT_BACKEND_URL=http://localhost:8000`.
- **Deploy:** deploy `web` (Next) + `server` (reachable FastAPI).
  Set `AGENT_BACKEND_URL` in the web deployment.

## Env vars

| Variable | Default | Notes |
|---|---|---|
| `AGORA_APP_ID` | — | required |
| `AGORA_APP_CERTIFICATE` | — | required |
| `OPENAI_MODEL` | `gpt-4o-mini` | OpenAI model for the assistant |
| `OPENAI_API_KEY` | — | optional for static mode; **required for generated mode** (V3 generates fillers only with a BYO OpenAI/Groq/xAI LLM whose key is a `$secrets` reference; a raw key is stored in the `fillerwords` secret set, or `FILLER_SECRET_SET_NAME`) |
| `OPENAI_BASE_URL` | OpenAI chat completions | BYO URL, used only with `OPENAI_API_KEY` |
| `TTS_VOICE` | `English_captivating_female1` | MiniMax TTS voice |
| `AGENT_GREETING` | built-in | Optional opening line override |
| `FILLER_SECRET_SET_NAME` | `fillerwords` | Project secret set for a raw key in generated mode; 1-64 letters, digits or underscores. An existing set's key is replaced with a logged warning |
| `FILLER_WORDS_MODE` | `static` | Initial web selection (via `/filler_config`) and default when `/startAgent` omits `fillerWordsMode` |

## Patterns

- Keep the web client calling `/api/*`; hide backend placement behind Next rewrites.
- Keep token generation and the App Certificate in `server/`.
- `OPENAI_API_KEY` is optional for static mode: Agora manages the OpenAI key by
  default (keyless). Generated mode returns HTTP 400 without it.
- Generated mode sends the key as a project secret reference. A raw key is
  stored once per process in the `fillerwords` secret set (or
  `FILLER_SECRET_SET_NAME`; key `openai_api_key`) and referenced as
  `$secrets.<set>.openai_api_key`; static mode sends the key directly. Replacing
  an existing set's key logs a warning; never log the key value. Do not send a
  raw key with generated fillers: Prod rejects it.
- Edit `FILLER_PHRASES` in `server/src/filler_config.py` to customise the filler list.
- Read `/api/filler_config` before enabling the mode selector. Use the backend's
  `default_mode` for the initial selection and preserve later user selections.
- Both modes use `FILLER_RESPONSE_WAIT_MS = 1500`, matching the Engine default.
  Primary LLM content before the deadline cancels the filler; generated content
  that is not ready at the deadline uses the static fallback.
- `build_filler_words()` and `build_graceful_stop()` are pure functions — test them
  without any agora_agent import.
- V3 filler shape: `{enabled, trigger: {mode: "fixed_time", response_wait_ms},
  content: {mode: "static", phrases, selection_rule}}` or `content: {mode:
  "generated", instructions, fallback_strategy}`. V3 has no
  `context_message_limit` or `history_character_limit`.

## Anti-patterns

- Do not reintroduce `llm/` or the `CustomLLM` vendor.
- Do not reintroduce Next Route Handlers for agent/token logic.
- Do not put `PORT` in `server/.env.example` (it would clobber the random port
  that `verify:local:fastapi` injects via `load_dotenv(override=True)`).
- Do not link to `docs/ai/` — that progressive-disclosure tree is not present yet.
- Do not make static mode need a key. Do not add a separate filler provider
  configuration; generated mode uses the session's BYO LLM. Legacy `FILLER_LLM_*`
  variables are ignored.

## Commands

```bash
bun run setup
bun run dev
bun run doctor
bun run doctor:local
bun run verify         # web-only, no creds
bun run verify:local   # full local gate
```

Narrower checks: `bun run verify:backend`, `bun run verify:local:fastapi`,
`bun run verify:web:proxy`.

## Done criteria

1. Run the narrowest relevant verification command.
2. Web-affecting changes: `bun run verify:web` passes.
3. Backend-affecting changes: `bun run verify:local` (or narrower
   `verify:local:fastapi` / `verify:backend`) passes.
4. If you change required env vars or setup steps, update the root README,
   the relevant module README, and `server/.env.example` together.

## Git conventions

- Conventional Commits: `type: description` or `type(scope): description`
  (`feat`, `fix`, `chore`, `test`, `docs`). Lowercase after the prefix, present
  tense.
- No AI tool names in commit messages or PR descriptions. No `Co-Authored-By`
  trailers. No `--no-verify`. No git config changes.
- Branch names: `type/short-description` (e.g. `feat/add-filler-phrases`).
