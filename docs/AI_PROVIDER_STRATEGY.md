# AI Provider Strategy

Date: 2026-08-16 (decision updated 2026-12-16)

## Decision

**2026-12-16, owner order (revokes the 2026-12-15 Gemini-only order):
OpenCode Go with `deepseek-v4.1-flash` is the primary again** for chat
(Cerebro), background jobs, experts/debate and thesis narratives.
Production runs `LLM_PROVIDER=opencode-go` (also the code and compose
default, so an env swap that loses the variable stays on the approved
primary). Gemini is only a free-tier backup after Go fails: it joins
the chain solely with `GEMINI_API_KEY` plus
`GEMINI_FREE_PLAN_CONFIRMED=true` (a key on a billed project never
runs). `LLM_PROVIDER=gemini` remains available as an explicit
Gemini-only mode (`gemini-3.5-flash-lite` -> `gemini-3.8-flash`,
fail-closed without key/free-plan confirmation, no Go/free/BYOK); it
is not the default and not the production mode.

GerarAI's brain is **OpenCode Go with `deepseek-v4.1-flash`**, covered by the
owner's already-contracted OpenCode Go subscription. It is not a new provider
and it is not billed per token: the cost is the existing subscription.

```text
https://opencode.ai/inference/go/openai/v1/chat/completions
```

The owner approved this model explicitly. Decision 2026-10-27 (revised the same
day): OpenCode Go with DeepSeek V4.1 Flash is always the primary, and backups
only run **after Go fails** (an error, an unusable answer, or Go running out of
its time budget, which is 2/3 of the chat budget). There is no race and no
2-second head start any more. `GROQ_CHAT_FALLBACK_ENABLED`,
`GEMINI_CHAT_FALLBACK_ENABLED` and `OPENROUTER_CHAT_FALLBACK_ENABLED` default to
`auto`: the backup is armed only if its key (and, for Groq and Gemini, the
free-plan confirmations) exists. `true` arms it and fails provider construction
when the key or a confirmation is missing. `false` turns it off completely.
A backup answer is never presented as Go's: the chat prepends
«Respondido por respaldo (Groq) porque OpenCode Go falló: <motivo>», the
`fallback_trail` names the Go failure first, and a `llm.fallback` warning plus
the per-call `llm.call` lines record provider, model and reasoning effort. The
debate chain does not append the free OpenCode models behind the Go model, and
with a tenant key it uses the tenant provider.

- OpenCode free (`deepseek-v4.1-flash-free` on `/zen/v1`, same platform
  key, zero spend): first backup after Go in chat, background and debate.
- Gemini AI Studio (`gemini-3.5-flash-lite` -> `gemini-3.8-flash`):
  backup after OpenCode free; requires confirming the key's project has
  no billing. Never runs before Go fails, never in a race.
- Groq (`openai/gpt-oss-120b`) and OpenRouter `:free`: builders kept in
  code but not wired into the platform chain.
- Free OpenCode models (`deepseek-v4.1-flash-free`, `space-bunny-free`) remain
  available as verified-free legacy/reserve, normally through the optional
  local bridge.

## Approved models and startup guard

`GO_SUBSCRIPTION_MODELS = {"deepseek-v4.1-flash"}` is the owner-approved
subscription model; `VERIFIED_FREE_MODELS` keeps the real free models. The
guards accept `deepseek-v4.1-flash` only when the Go subscription is confirmed
(`CHAT_GO_SUBSCRIPTION_ENABLED=true`), and never claim it is free.

In production, startup fails with a clear error if `OPENCODE_GO_MODEL` (or a
non-empty `OPENCODE_GO_FALLBACK_MODEL`) is neither a verified free model nor
the approved Go model. Every value in `LLM_MODEL_OVERRIDES` is checked too:
for example `LLM_MODEL_OVERRIDES={"chat": "paid-model-unknown"}` aborts
startup instead of bypassing the guard. The only escape hatch is the explicit,
audited `OPENCODE_GO_ALLOW_UNVERIFIED_MODEL=true`; it is never a silent
override and it does not waive the Gemini/OpenRouter plan confirmations below.

`/health/ready` applies the same checks without generating anything or calling
remote providers: disabled provider, missing key, invalid URL, an unapproved
main/fallback/override model, or an unsafe cascade member returns 503. Only a
local bridge URL is probed (`/health`, short timeout); the official Go
endpoint is never contacted by readiness.

With `LLM_PROVIDER=cascade`, production startup and readiness also require
that every configured member is free/approved: `GEMINI_FREE_PLAN_CONFIRMED=true`
when `GEMINI_API_KEY` is set, an `OPENROUTER_MODEL` ending in `:free` when
`OPENROUTER_API_KEY` is set, and an owner-approved Go model/fallback when
`OPENCODE_GO_API_KEY` is set. At least one member key is required.

## Configuration

```env
LLM_ENABLED=true
LLM_PROVIDER=opencode-go
OPENCODE_GO_API_KEY=replace_with_the_owner_subscription_key
OPENCODE_GO_BASE_URL=https://opencode.ai/inference/go/openai/v1
OPENCODE_GO_MODEL=deepseek-v4.1-flash
OPENCODE_GO_FALLBACK_MODEL=
OPENCODE_GO_REASONING_EFFORT=low
OPENCODE_GO_CHAT_REASONING_EFFORT=low
CHAT_TOTAL_TIMEOUT_SECONDS=45
CHAT_GO_SUBSCRIPTION_ENABLED=true
CHAT_GO_SUBSCRIPTION_BASE_URL=https://opencode.ai/inference/go/openai/v1
OPENCODE_GO_ALLOW_UNVERIFIED_MODEL=false
LLM_MODEL_OVERRIDES=
```

Single source of truth: `app/core/config.py` defines the defaults (Go endpoint,
`deepseek-v4.1-flash`, no implicit fallback, `low` general/chat reasoning,
45 s chat budget). `docker-compose.prod.yml` and the env examples pass or
document the same values to backend and workers.

## Reasoning effort per task

Measured 2026-10-27 with 140 real `deepseek-v4.1-flash` calls:
`low` matches `high`/`max` quality in every section except a small
portfolio-analysis margin, and `high`/`max` take 1.5-2.7x longer (more
Go quota per call). The per-section table
(`LLM_REASONING_EFFORT_DEFAULTS`, overridable with
`LLM_REASONING_EFFORT_BY_SECTION` JSON) therefore spends reasoning only
where it pays:

| Section | Effort | Why |
| --- | --- | --- |
| `chat_consulta`, `chat_general` | `low` | Interactive, balanced: same quality, answers inside the 45 s budget |
| `chat_cartera` | `high` | Full-portfolio analysis, the one measured margin |
| `tesis_profunda` | `high` | Deep thesis narrative: asynchronous, 16,000 output tokens, owner asked for maximum quality (2026-12-16) |
| `tesis_noticias`, `debate` | `low` | News narrative and interactive debate (12 s/member cap) |
| `extraccion`, `traduccion_titular`, `segundo_orden`, `asts` | `low` | Background/structured work: efficient, quota-sparing |

Provider-level defaults (`OPENCODE_GO_REASONING_EFFORT`,
`OPENCODE_GO_CHAT_REASONING_EFFORT`) are `low`; a per-request section
effort always wins over the provider default. Thesis narratives use
the global Go provider by default, with the same sequential backup
chain as chat/background (OpenCode free, then Gemini only with the
free plan confirmed) and thesis-sized output budgets (16,000 tokens),
so an exhausted Go quota degrades the narrative to a named backup
instead of omitting it; if the whole chain fails the narrative is
omitted, never faked. The cost guard verifies that chain member by
member (approved Go model, verified free model, Gemini only with
`GEMINI_FREE_PLAN_CONFIRMED=true`); the generic cascade stays
rejected by that guard. `THESIS_GO_ENABLED=true` only
separates key/quota accounting, has no backup by design and fails
closed without its own key. Tenant BYOK keys never mix with platform
backups in any chain.

`OPENCODE_GO_REASONING_EFFORT` is sent as `reasoning_effort` only to the models
listed in `OPENCODE_GO_REASONING_EFFORT_MODELS` (default includes the Go model
and the free legacy models). An empty value disables the parameter.

Long calls (document/principle extraction, theses, KPIs) keep a 120 s
per-attempt timeout, one retry and a 250 s total cap (`LLM_TIMEOUT_SECONDS`,
`LLM_MAX_RETRIES`, `LLM_TOTAL_TIMEOUT_SECONDS`). The interactive chat has its
own 45 s budget (`CHAT_TOTAL_TIMEOUT_SECONDS`); Go gets 2/3 of it and
backups start only after Go fails or exhausts its share. The background chain retries once in
`SequentialFallbackProvider`, not inside the primary.

## Optional local bridge (free/legacy only)

The bridge (`data-engine/bridge/opencode_bridge.py`, port 4098) is no longer
the production requirement. It remains an optional path for verified free
models or legacy deployments: set `OPENCODE_GO_BASE_URL` to the bridge URL,
`OPENCODE_GO_MODEL` to a verified free model (for example
`deepseek-v4.1-flash-free`) and disable the Go chat switch. It has no streaming, no tools (400 on `tools`),
translates `response_format json_schema` into a prompt instruction, and has no
own auth (internal network only). Its `/health` endpoint is what readiness
probes when the URL is local.

## Chat chain

`create_chat_llm_provider` uses the Go subscription primary by default (model
pinned to `deepseek-v4.1-flash`). A paid/unapproved primary, fallback or
override is rejected before any network call; the default configuration never
returns `chat_primary_not_verified_free`. `LLM_PROVIDER=disabled` (or
`LLM_ENABLED=false`) does not build the Go primary or any backup: chat returns
`disabled_by_configuration` and readiness stays 503. Groq/Gemini/OpenRouter
only join when their keys and free-plan confirmations are present (flag
`auto`, the default) or their flag is `true`; otherwise they are not built.

`OPENCODE_GO_FALLBACK_MODEL` is passed to the Go subscription primary. If the
primary model fails, the adapter retries once with that model; the fallback
must remain owner-approved and empty means no implicit fallback. Chat responses
use the Redis response cache only inside the verified tenant scope; without a
tenant the cache fails closed (no read/write), and responses obtained through a
model fallback are never cached.

## Free cascade (optional provider)

`LLM_PROVIDER=cascade` builds `CascadeProvider`: Gemini AI Studio
(`gemini-3.8-flash`) -> OpenRouter `:free` -> OpenCode, using only members with
a key. In production each configured member must pass the guards above (Gemini
free plan confirmed, OpenRouter model ending in `:free`, approved Go model),
and `LLM_MODEL_OVERRIDES` cannot introduce a paid model. Per-member timeouts
(~20 s) sit under a 60 s total cap. Privacy: with
cascade, any prompt can reach the Gemini free tier (Google may use it to
improve its products); cost-guarded flows (LLM proposals, bottleneck, news
narrative) reject cascade outright. OpenRouter `:free` does not guarantee
strict `json_schema`.

## Task routing

All task routes default to `deepseek-v4.1-flash` (the owner-approved Go model):
extraction, classification/news materiality, chat, thesis updates, deep
research, red-team review, document synthesis and tool workflows. A
`OPENCODE_GO_MODEL` or task override can change the model, but production
enforces the approved-model guard above.

## Cost and reliability

OpenCode Go applies its subscription quotas and model limits; this is a fixed
subscription, not a per-token charge. Free models are EUR 0 but lower quality
and may be unavailable via direct API (403 `FreeTierError`); that is why they
now live behind the optional bridge/legacy path. GerarAI keeps request timeout,
retry, daily cap and monthly cap controls so expensive workflows stay bounded.
Provider failures surface as typed LLM errors and never create unsupported
financial facts.

The API key is a secret and must live only in local `.env` files or deployment
secret stores. It must never be committed, placed in `config.yaml`, or exposed
in client-side code.

See the official model/endpoint list at:

https://opencode.ai/docs/zen/
