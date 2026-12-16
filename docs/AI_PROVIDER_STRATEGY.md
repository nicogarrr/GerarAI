# AI Provider Strategy

Date: 2026-08-16 (decision updated 2026-12-16)

## Decision

**2026-12-16, owner order (revokes the 2026-12-15 Gemini-only order):
OpenCode Go with `deepseek-v4.1-flash` is the primary again** for chat
(Cerebro), background jobs, experts/debate and thesis narratives.
The code and Compose default to `LLM_PROVIDER=opencode-go`. This is a
target configuration, **not evidence of the provider currently serving a
request**. An existing explicit environment setting wins. Gemini is only a
free-tier backup after Go fails: it joins
the chain solely with `GEMINI_API_KEY` plus
`GEMINI_FREE_PLAN_CONFIRMED=true` (a key on a billed project never
runs). `LLM_PROVIDER=gemini` remains available as an explicit
Gemini-only mode (`gemini-3.5-flash-lite` -> `gemini-3.8-flash`,
fail-closed without key/free-plan confirmation, no Go/free/BYOK); it
is not the default.

### What “1214” means

OpenCode Go exposes `deepseek-v4.1-flash` at
`https://opencode.ai/inference/go/openai/v1/chat/completions`.
The [OpenCode registry at the time of this rollout](https://github.com/anomalyco/models.dev/blob/e97d976508b4132589bb20640c1b6394d865a645/providers/opencode-go/models/deepseek-v4.1-flash.toml#L1-L9)
maps it to base model `deepseek/deepseek-v4.1-flash-1214`. Send the
**regular alias**, not a made-up suffixed API ID, `-fast`, `-free` or Pro.
The alias may advance upstream: do not claim a permanently pinned revision.

The interactive chat does not race providers. It gives the primary up to
two thirds of its deadline and tries the next configured provider only
after timeout, failure or rejection. Read the actual provider, model and
`fallback_trail` for the served answer. A tenant key stays on its own
provider; it must not fall through to platform credentials.

- OpenCode free (`deepseek-v4.1-flash-free` on `/zen/v1`, same platform
  key, zero spend): first backup after Go in chat, background and debate.
  Background includes bottleneck discovery, second-order news, inferred
  valuation inputs, LLM proposals, proPicks review and KPI extraction
  (all via `create_background_llm_provider`); the long thesis writer
  (`thesis_v2`) deliberately has no backup and stops honestly on
  quota/402 instead of switching model mid-thesis.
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
LLM_MODEL_OVERRIDES={}
LLM_DAILY_CAP_EUR=1.50
LLM_MONTHLY_CAP_EUR=40.00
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

**Do not confuse narratives with the long v2 writer.**
`generate_thesis_v2` passes its own global provider to the expert
reasoner, with up to 24,000 output tokens per part and separate
600 s / 900 s transport limits. On a provider HTTP 402 or 429,
`STOP_HTTP` stops that run rather than retrying through another key or
the 16,000-token narrative chain. With no valid sections it saves no
thesis; already accepted sections may be reported as partial.

`OPENCODE_GO_REASONING_EFFORT` is sent as `reasoning_effort` only to the models
listed in `OPENCODE_GO_REASONING_EFFORT_MODELS` (default includes the Go model
and the free legacy models). An empty value disables the parameter.

General long calls (document/principle extraction, KPIs) keep a 120 s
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
`disabled_by_configuration` and readiness stays 503. OpenCode free and Gemini are optional
backups, never a paid replacement for exhausted quota. Do not send the Go
subscription ID as the free model to Zen: it is a separate endpoint.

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

1. Check the [Go console and usage limits](https://opencode.ai/docs/console/go/).
   Keep **Use balance off** to avoid pay-as-you-go when the subscription
   runs out. The app cannot verify this switch. Check rolling, weekly and
   monthly headroom with `GET https://opencode.ai/inference/go/v1/usage`;
   missing telemetry does not establish that quota is available.
2. Keep the Go key in the deployment secret store. Review the generated
   Compose services against the running services with a dry run before
   replacing anything. Check provider/model and budget flags in the API
   and workers without dumping the environment. Roll out the same code and
   settings to each. Do not enable extra polling or background jobs just
   to change the provider.
3. `LLM_DAILY_CAP_EUR` and `LLM_MONTHLY_CAP_EUR` are estimates enforced by
   budget-aware flows, not a provider bill or a substitute for step 1.
   Keep the existing free-only policy. Set `LLM_RUN_GUARD_MAX_POSTS` above
   zero only with a tested Redis store and all token, host, model and
   time limits. `LLM_RUN_GUARD_REQUIRED=true` is for isolated guarded runs:
   ordinary unguarded chat would be blocked, including its backup path.
4. Readiness is a configuration check, not an inference test. Verify a
   synthetic, non-personal chat question that needs a model and a test
   thesis with public or fixture inputs. Check actual provider, model,
   reasoning effort and usage, then reopen the thesis without another
   model request. Never count a deterministic local answer as a Go call.
   Explicit subscription exhaustion and payment holds are shared by key
   **within one process**. Workers do not share in-memory timers.
5. On failure roll back the release and its settings together. To run
   Gemini only, explicitly select `LLM_PROVIDER=gemini` with its configured
   key and verified free-plan confirmation, then recheck API and workers.
   Do not turn on billing or switch to an unverified model as a workaround.

The API key is a secret and must live only in local `.env` files or deployment
secret stores. It must never be committed, placed in `config.yaml`, or exposed
in client-side code.

See the official model/endpoint list at:

https://opencode.ai/docs/console/go/
