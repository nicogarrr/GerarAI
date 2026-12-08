# GerarAI

<p><img src="docs/images/gerarai-logo.png" alt="GerarAI" width="220" /></p>

**Investment research that keeps company evidence, valuation, versioned theses and portfolio decisions together.**

[![CI](https://github.com/nicogarrr/GerarAI/actions/workflows/ci.yml/badge.svg)](https://github.com/nicogarrr/GerarAI/actions/workflows/ci.yml)
[![Coverage](https://github.com/nicogarrr/GerarAI/actions/workflows/coverage.yml/badge.svg)](https://github.com/nicogarrr/GerarAI/actions/workflows/coverage.yml)
[![CodeQL](https://github.com/nicogarrr/GerarAI/actions/workflows/codeql.yml/badge.svg)](https://github.com/nicogarrr/GerarAI/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/nicogarrr/GerarAI?include_prereleases&label=release&color=orange)](https://github.com/nicogarrr/GerarAI/releases)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)
[![Live app](https://img.shields.io/badge/live-gerarai.duckdns.org-green)](https://gerarai.duckdns.org)
[![Next.js 16](https://img.shields.io/badge/Next.js-16-black?logo=next.js)](package.json)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](data-engine/pyproject.toml)

> **Status:** v0.7.0 (3 December 2026) is the current production release: 373 published theses, 338 companies with a complete decision and 0 blocked theses without a declared cause; pricing remains hidden. Tax filing validation with real IBKR portfolios and Telegram delivery still require owner data.
> Last updated: 7 December 2026. Changes merged after the v0.7.0 tag are listed in [New since v0.7.0](#new-since-v070); the full release history is in [CHANGELOG.md](CHANGELOG.md) and [docs/RELEASE_0.7.md](docs/RELEASE_0.7.md).
> Live at [gerarai.duckdns.org](https://gerarai.duckdns.org) (access by request).
> The user interface is in Spanish (es-ES); code, APIs and this document are in English.
> **Not financial advice.** See the [disclaimer](#disclaimer).

## A quick look

<p><img src="docs/images/readme/hero.jpg" alt="GerarAI: portfolio overview on desktop and mobile, with sample data" width="100%" /></p>

**Your portfolio, your theses and your Spanish tax draft in one place.** Real UI captures, shown in the app's Spanish interface, with an invented sample portfolio.

<p><img src="docs/images/readme/demo.gif" alt="GerarAI walkthrough: portfolio overview, positions, tax report and watchlist" width="100%" /></p>

<table>
  <tr>
    <td width="33%"><img src="docs/images/readme/cartera-posiciones.jpg" alt="Portfolio positions with average cost, value and unrealised P/L" /></td>
    <td width="33%"><img src="docs/images/readme/impuestos-irpf.jpg" alt="Draft Spanish IRPF tax report with FIFO and the 2-month rule" /></td>
    <td width="33%"><img src="docs/images/readme/watchlist.jpg" alt="Watchlist with signals and per-stock analysis" /></td>
  </tr>
  <tr>
    <td><b>Portfolio</b><br/>Positions with average cost, value and unrealised P/L in euros.</td>
    <td><b>Taxes (IRPF)</b><br/>Draft capital-gains and dividend report with FIFO and the 2-month rule.</td>
    <td><b>Watchlist</b><br/>The stocks you follow, with their analysis and signals.</td>
  </tr>
</table>

<sub>Real app screenshots from a local run (Next.js + backend on SQLite) with the E2E test account and invented data: Northwind, Contoso, Fabrikam, Acme and Litware are sample companies; prices, amounts and trades are fictional. No real user data. Framed with <a href="https://github.com/benjitaylor/skills/tree/main/stageshow">Stageshow</a>.</sub>

### Screener

<table>
  <tr>
    <td width="65%"><img src="docs/images/readme/screener-desktop.jpg" alt="Screener on desktop: one-click filters with a save button each, and a results table for ROIC of at least 15 % over eight demo companies" /></td>
    <td width="35%"><img src="docs/images/readme/screener-mobile.jpg" alt="Screener on a 390 px phone: the results section with one full result card for a demo company" /></td>
  </tr>
</table>

<sub>Real UI from a local Next.js run (E2E test account) against a **minimal fake API with invented demo data**, not the real backend: the eight companies (Northwind, Contoso, Fabrikam, Acme, Litware, Tailspin, Wingtip, Adventure Works, all marked "(demo)") and their ROIC values are made up. No real user data. Other screens (company workspace, calendar) are not shown here because they need the full backend.</sub>

## The research loop

1. Open a company workspace and inspect its data coverage and sources.
2. Run the available valuation and thesis workflow. Follow the backend job phases rather than an estimated completion percentage.
3. Review the thesis, its audit results and unresolved risks. Generation success is not publication.
4. Publish an eligible version through the manual approval flow, then check whether the knowledge-library sync succeeded.
5. Revisit the evidence alongside your watchlist, portfolio and decision journal.

**Scope:** Interactive Brokers Flex is an import and reconciliation path, not an order-entry interface. Paper trades are not live broker orders. Tax outputs are drafts, not submitted returns. Provider availability, completeness and cost depend on your configuration and service plans.

**Start here:** [Quick start](#quick-start) · [Architecture](docs/ARCHITECTURE.md) · [Release checklist](docs/RELEASE_READINESS.md) · [Security](SECURITY.md)

## New since v0.7.0

Merged into `main` after the v0.7.0 tag. Each item links to its pull request. Open pull requests are not listed as merged until they are merged.

### 3–5 December 2026

- **Thesis inputs inferred by the brain**: an "Inferencia cerebro" button on pending data. The existing LLM pipeline reads only already-ingested documents with an https URL and saves each estimate as a declared input with its basis and source. Inputs without enough basis stay pending and are never invented. Limited to 10 inference calls per tenant per day ([#6826](https://github.com/nicogarrr/GerarAI/pull/6826)).
- **Home attention API**: "Requieren atención" is grouped by company and now carries a severity label and an alert counter per company (backend change; [#6750](https://github.com/nicogarrr/GerarAI/pull/6750)).
- **Official earnings-call transcripts as a clean PDF**, with parsed speakers and the official source in the footer ([#6837](https://github.com/nicogarrr/GerarAI/pull/6837)).
- **Cerebro tools**: Sharpe ratio of the real portfolio (minimum 60 observations, otherwise N/D with data-quality warnings) ([#6744](https://github.com/nicogarrr/GerarAI/pull/6744)) and European option theoretical price and Greeks, computed deterministically from explicit inputs ([#6742](https://github.com/nicogarrr/GerarAI/pull/6742)).
- **Sign-up auto-approval gate**: fail-closed and off by default (needs `ALLOW_AUTO_APPROVE=true`), with a switch to turn it off without a deploy, per-IP approval quotas and a list of accounts it approved in the last 24 hours that can be revoked ([#6838](https://github.com/nicogarrr/GerarAI/pull/6838), [#6845](https://github.com/nicogarrr/GerarAI/pull/6845)).

### 6–7 December 2026

- **Valuation routing by reference industry** and exclusion of preferreds, funds and capital-markets names from the thesis sweep ([#7135](https://github.com/nicogarrr/GerarAI/pull/7135)).
- **FCF fallback to the latest matched fiscal year** (capped at 2 fiscal years, with the period shown) ([#7134](https://github.com/nicogarrr/GerarAI/pull/7134)).
- **Audit fix**: a derived claim is now supported by its components with their source (`derived_from`) ([#7141](https://github.com/nicogarrr/GerarAI/pull/7141)).
- **Data-source hardening**: `/api/health/data-sources` now requires an ops token for quota and brake details ([#7133](https://github.com/nicogarrr/GerarAI/pull/7133), [#7137](https://github.com/nicogarrr/GerarAI/pull/7137)).
- **Quote and feed fixes**: delayed quotes only in the regular session ([#7132](https://github.com/nicogarrr/GerarAI/pull/7132)); Yahoo gate uses a real Lua check with `Retry-After` and a timezone-free date ([#7142](https://github.com/nicogarrr/GerarAI/pull/7142)).
- **Tests**: `test_single_alembic_head` now points at the real Alembic head, `0159` ([#7136](https://github.com/nicogarrr/GerarAI/pull/7136)).

### Open, not yet merged (as of 7 December 2026)

- **Third-party notices** (`THIRD_PARTY_NOTICES`) plus a source-code link and hygiene ([#7148](https://github.com/nicogarrr/GerarAI/pull/7148)).
- **i18n**: deterministic, mergeable `en.compact.json`, one area per line ([#7149](https://github.com/nicogarrr/GerarAI/pull/7149)).
- **Guards**: alerts-load-error after the overview GET, shell pin 93 → 97, delivery-channels without Spanish ([#7150](https://github.com/nicogarrr/GerarAI/pull/7150)).
- **Release docs**: changelog to v0.7.0, `PRODUCT_VISION` to Oracle production, backend to 0.7.0 ([#7151](https://github.com/nicogarrr/GerarAI/pull/7151)); `RELEASE_READINESS` aligned with 0.7.0 and 0.6.1 marked historical ([#7152](https://github.com/nicogarrr/GerarAI/pull/7152)).
- **LLM endpoint**: OpenCode Go via `/inference/go/openai/v1` (old `/zen/go/v1` still accepted) ([#7153](https://github.com/nicogarrr/GerarAI/pull/7153)); **i18n**: measurement for #6608 on the move to `researchShared` ([#7154](https://github.com/nicogarrr/GerarAI/pull/7154)).

## Contents

- [A quick look](#a-quick-look)
- [The research loop](#the-research-loop)
- [New since v0.7.0](#new-since-v070)
- [What it is](#what-it-is)
- [Key features](#key-features)
- [Cerebro: what it can and cannot do yet](#cerebro-what-it-can-and-cannot-do-yet)
- [Knowledge library and RAG: what is actually indexed](#knowledge-library-and-rag-what-is-actually-indexed)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Data sources](#data-sources)
- [Testing and quality gates](#testing-and-quality-gates)
- [Quality gates at a glance](#quality-gates-at-a-glance)
- [Deployment](#deployment)
- [Project structure](#project-structure)
- [Roadmap](#roadmap)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Contributing](#contributing) · [Security](#security) · [License](#license) · [Disclaimer](#disclaimer)

## What it is

GerarAI is a long-term investor's memory. It is not another market terminal or a DCF factory: it is where the reasons you own or follow each company live, together with the evidence that supports the thesis, the evidence that contradicts it, and how both change over time.

Three principles shape the codebase:

- **No invented data.** The product aims to keep source-backed figures distinct from inferred or unavailable data (`OFICIAL`, `INFERIDO`, `SIN_DATOS`). When a provider is missing or fails, the coverage is shown as unavailable instead of being filled in.
- **Deterministic numbers, generative prose.** Valuation, signals and tax figures are computed in code with a calculation trace. Deterministic calculations are kept separate from LLM-written prose, which still needs source and claim checks.
- **Cost-aware configuration.** Prefer free data and approved provider access. Free tiers, existing subscriptions and self-hosting are different cost models; no preset guarantees a zero bill.

The full product rationale is in [docs/PRODUCT_VISION.md](docs/PRODUCT_VISION.md).

## Key features

### Research and valuation

- **Company workspace** (`/research/[ticker]`): one coherent snapshot per company with financials, filings, news, ownership and insider activity.
- **Deterministic valuation engines**: DCF, SOTP, pre-revenue, banks, insurers, REITs, holding companies and commodity producers, each with a calculation trace. Valuation is computed from `FinancialFact` records; it does not use RAG or news as inputs.
- **Long-term fundamental modelling**: a source-aware 5–10 year engine with bear/base/bull driver forecasts, funding roll-forward, revenue and FCF bridges, reverse DCF and "what must be true" ([docs/PRODUCT_VISION.md](docs/PRODUCT_VISION.md)).
- **Point-in-time guard**: historical multiples evaluated `as_of` a past date only use prices up to that date and SEC figures whose filing date precedes it, preventing look-ahead bias.
- **Insider signals**: SEC Form 4 purchases with cluster-buy detection, plus CNMV filings and significant holdings for Spanish issuers.

### Theses

- **Versioned investment theses** with an audit trail, claims linked to supporting and contradicting evidence, and invalidation rules.
- **Devil's advocate debate**: an automated bull/bear debate whose verdict is persisted on the thesis.
- **Scenarios and projections** per thesis, plus EPUB export for e-readers.
- **Manual publication workflow** in the app, with audit-status checks and explicit risk confirmation when required. Telegram alerts do not imply a working thesis-approval interface.
- **Publication gate**: a thesis that asserts a publishable valuation requires a current publishable model; otherwise it is held with values set to `null` and rating `insufficient_data`.

### Cerebro (AI copilot)

- A chat assistant grounded in your portfolio, watchlist, filings and knowledge library, with **cited answers** that point back to their sources.
- Defaults to OpenCode Go (`deepseek-v4.1-flash`, reasoning effort `high`) with optional free-tier fallbacks. If every provider fails, it answers in a clearly labelled deterministic mode rather than generating text. Provider strategy: [docs/AI_PROVIDER_STRATEGY.md](docs/AI_PROVIDER_STRATEGY.md).
- **Deterministic tools**: portfolio Sharpe ratio, European option price and Greeks, and a watchlist ranking by margin of safety — computed in code, not generated by the LLM.
- See [Cerebro: what it can and cannot do yet](#cerebro-what-it-can-and-cannot-do-yet) for the honest current state.

### Portfolio

- Positions and transactions with **XIRR** and portfolio intelligence (concentration, risk, stress scenarios).
- **Interactive Brokers** import via Flex Query, with reconciliation ([docs/PORTFOLIO_IBKR_RECONCILIATION.md](docs/PORTFOLIO_IBKR_RECONCILIATION.md)).
- Multi-currency positions with FX attribution.
- **Decision journal** with trade-linking workflows. Review ambiguous or incomplete matches rather than treating date proximity as proof of a trade association.
- **Paper trading** ([docs/paper-trading.md](docs/paper-trading.md)): simulated trades only — never live broker orders — and not yet connected to Cerebro's answers.

### DCA entry signals and alerts

- **Tiered DCA engine**: deterministic, look-ahead-free monthly levels from 1X to 4X of the base contribution, plus light and strong trim zones, for every watchlist and portfolio name.
- Per-ticker hit-rate history and **email alerts** when a level changes.
- **Rule-based alerts** on price, news and earnings, delivered by email or Telegram ([docs/telegram-outbound-alerts.md](docs/telegram-outbound-alerts.md)).

### Discovery

- **Screener** over stored fundamentals and quotes.
- **Watchlist** with DCA levels and quick evaluation.
- **ProPicks** page with curated picks.
- Earnings, dividend and macro calendars; market overview and themes.

### Tax (Spain)

- **Draft tax report** for the Spanish IRPF (capital gains and dividends) using official ECB exchange rates on each transaction date, and a **Modelo 720** draft. These are working drafts for review, not filings. Filing-ready validation is blocked on owner data (taxpayer details and 3–5 real IBKR portfolios); see [docs/RELEASE_0.7.md](docs/RELEASE_0.7.md).

### Knowledge library (RAG)

- Upload PDF and Markdown documents, extract principles, approve them and query them with hybrid semantic search (Qdrant plus local embedding models; no paid embedding API).
- Optional Obsidian integration and a knowledge graph with search, selected-node context, keyboard controls and export. This is a graph of evidence and concepts, not a project-task scheduler.
- See [Knowledge library and RAG: what is actually indexed](#knowledge-library-and-rag-what-is-actually-indexed) for the verified corpus and the two RAG systems.

## Cerebro: what it can and cannot do yet

This section states the current state honestly, as of 7 December 2026. A structured investment recommendation — one answer combining valuation, RAG, news, screener, portfolio, DCA, alerts, insiders and tax, with why, sources, confidence and risks — does **not** exist yet. That is the next major piece of work; nothing below should be read as promising it today.

**What works today:**

- Chat grounded in portfolio, watchlist, theses, diary, plan and tax context, with cited answers and a confidence value that is calculated on the backend.
- Deterministic answers before LLM answers: a watchlist ranking by margin of safety (cheapest names first, with DCA guidance), portfolio Sharpe, option Greeks, and research-assistant facts with up to 6 dated citations.
- Fail-closed behaviour: without verified sources the chat abstains (`insufficient_data`, confidence 0.2) instead of inventing an answer; numbers in an answer are checked against the context before they are shown.
- The backend already generates `proposed_actions` (for example, "create the first thesis" or "review unverified claims"), and the chat synthesis service computes confidence — but the current panel does not display either yet.

**What does not work yet, or is switched off:**

- **No recommendations.** Questions about buying or selling are deliberately routed away from the deterministic tools, and the portfolio analysis states it is not a recommendation.
- **Expert team off by default.** The multi-expert review (`EXPERT_TEAM_ENABLED`, default `False`) runs a plan, parallel experts, a merge and a judge that only keeps cited claims — but it is disabled unless the flag is set, and it does not persist a verdict on the thesis.
- **News is cited, not fed into valuation or ranking.** News reaches the chat, the research assistant, alerts and theses as citations; it is not ingested into Qdrant and `valuation_service.py` does not read it.
- **Screener, news, insider and ProPicks data are not part of the answer context yet.** The context pack covers portfolio, watchlist, theses, notices, diary, plan and tax only.

## Knowledge library and RAG: what is actually indexed

Figures below are from [docs/RELEASE_0.7.md](docs/RELEASE_0.7.md) (3 December 2026) unless stated otherwise.

- **Doctrine library: 586 documents, 8,733 chunks** (Buffett, Munger, Marks, Numantia, Azvalor, Magallanes and private notes). The full Howard Marks anthology (1,641 pages) was in ingestion at release time.
- **Knowledge RAG v2: 3,020 points** with e5-large (1,024 dims), BM25 and reranker `BAAI/bge-reranker-v2-m3-int8`, over the doctrine library.
- **Company corpus: 917,675 SEC chunks, 213,052 IR chunks and 5,598 ESEF chunks** in the historical collection; 622,648 points in Qdrant.
- **Free corpus CLI**: rediscovers 75 sources (48 Buffett, 9 Azvalor, 5 Magallanes and Numantia); 74 were already duplicates by checksum.

**Two RAG systems, not yet unified — read this before enabling anything:**

- **Legacy RAG** (`portfolio_research_documents`, MiniLM 384 + BM25, RRF k=60): vector chat is opt-in via `CAVAAI_ENABLE_VECTOR_CHAT=1` and capped at 4 chunks in chat. On failure it returns an empty list.
- **Knowledge RAG** (`knowledge_rag_v1`): well designed on paper (child ≤200 / parent ≤900 chunks, 30-wordpiece overlap, per-tenant dedupe, citation verification by hash, abstention without verified citations) but **off by default** (`KNOWLEDGE_RAG_ENABLED=false`, API returns 503) with no real corpus or pilot run yet. Its pilot measurement (14 October 2026) was hit@6 21/38, below the proposed recall@6 ≥ 0.80 bar.
- **The historical library still runs on MiniLM 384.** Migrating it to e5-large + reranker is the declared next quality jump, not a one-day change.

## Architecture

```mermaid
flowchart LR
    U([Browser]) --> FE

    subgraph Frontend["Frontend (Oracle VM · docker-compose.frontend.yml)"]
        FE["Next.js 16 app<br/>App Router · server actions"]
    end

    FE -- "sessions" --> MDB[(MongoDB<br/>Better Auth)]
    FE -- "HMAC-signed /api/*" --> API

    subgraph Backend["Backend (Docker Compose)"]
        API["FastAPI data-engine"]
        WK["Dramatiq workers<br/>+ scheduler"]
        PG[(PostgreSQL<br/>canonical store)]
        RD[(Redis<br/>queues · cache)]
        QD[(Qdrant<br/>vector index)]
        MN[(MinIO<br/>document originals)]
        API --> PG
        API --> RD
        API --> QD
        API --> MN
        RD --> WK
        WK --> PG
    end

    API --> DP["Market and filings data<br/>SEC EDGAR · ESEF · Finnhub · Yahoo · FRED · ECB"]
    API --> LLM["LLM providers<br/>OpenCode Go (default) · optional free fallbacks"]
```

- **Frontend** (repository root): Next.js 16, React 19, TypeScript, Tailwind CSS 4, Radix UI / shadcn, Recharts and Lightweight Charts. Authentication uses Better Auth with MongoDB.
- **Backend** (`data-engine/`): FastAPI, SQLAlchemy 2 and Alembic on Python 3.12, with Dramatiq workers and a scheduler on Redis.
- **Storage**: PostgreSQL is the source of truth; Qdrant is a semantic index; S3-compatible object storage holds original documents. The production Compose file also includes an optional Garage profile; changing the object store requires the documented migration, not just a diagram edit.
- **Trust boundary**: the frontend calls the research API with HMAC-signed requests (300-second window; the tenant is the authenticated user ID).

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start

### Prerequisites

- Docker with Docker Compose v2
- Node.js 22 and npm, for running the frontend outside Docker
- Python 3.12 and [uv](https://docs.astral.sh/uv/), for running the backend outside Docker

### Option A: full stack with Docker

```bash
git clone https://github.com/nicogarrr/GerarAI.git
cd GerarAI
cp docker.env.example .env        # then fill in the keys you need (see Configuration)
docker compose up --build
```

In a second terminal, apply migrations and load the public company taxonomy:

```bash
docker compose exec backend python -m alembic upgrade head
docker compose exec backend python -m app.seed
```

Open <http://localhost:3000>. The seed installs only the global company taxonomy; it never creates portfolios or user data.

| Service | Host port |
| --- | --- |
| Frontend (Next.js) | 3000 |
| Backend (FastAPI) | 8000 |
| MongoDB | 27017 |
| PostgreSQL | 5432 |
| Redis | 6379 |
| Qdrant | 6333 (6334 gRPC) |
| MinIO API / console | 9002 / 9003 |

All ports bind to `127.0.0.1` by default.

### Option B: run frontend and backend locally

Start only the infrastructure with Docker:

```bash
cp docker.env.example .env
docker compose up -d mongodb postgres redis qdrant minio
```

Backend. It reads `.env` from its working directory, so it needs its own copy in `data-engine/` (keep `RESEARCH_AUTH_SECRET` identical in both files):

```bash
cd data-engine
cp ../docker.env.example .env
uv sync --frozen --extra test --extra dev --no-install-project
source .venv/bin/activate
python -m alembic upgrade head
python -m app.seed
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Frontend, from the repository root in another terminal:

```bash
npm ci
npm run dev
```

### Other options

- **GitHub Codespaces**: the repository ships a `.devcontainer/` that starts the full stack (Node 22, Python 3).
- **Windows**: `arrancar_gerarai.bat` starts the infrastructure in Docker, applies migrations and runs both servers locally.

## Configuration

All configuration is provided through environment variables. Templates:

- [`docker.env.example`](docker.env.example): local development and Docker Compose.
- [`.env.production.example`](.env.production.example): production backend.

Never commit a real `.env`; only the `.example` files are versioned. Generate secrets with `openssl rand -base64 32`.

### Minimal configuration

To get a first local run you only need the four secrets/URLs below; everything else has a safe default or stays disabled until you set it.

```env
MONGODB_URI=mongodb://root:<password>@127.0.0.1:27017/cavaai?authSource=admin
BETTER_AUTH_SECRET=<generate with openssl rand -base64 32>
BETTER_AUTH_URL=http://localhost:3000
RESEARCH_AUTH_SECRET=<generate with openssl rand -base64 32>
FMP_BACKEND_URL=http://127.0.0.1:8000
```

With only these set, the app runs with local data sources (SEC EDGAR, Yahoo, Stooq) and the LLM chat disabled (`LLM_ENABLED=false` behaviour: chat is unavailable and `/health/ready` returns 503 until a provider is configured). Add `FINNHUB_API_KEY` and `OPENCODE_GO_API_KEY` to enable quotes/news and Cerebro.

### Frontend variables (Next.js)

| Variable | Purpose | Required |
| --- | --- | --- |
| `MONGODB_URI` | MongoDB connection used by Better Auth | Yes |
| `BETTER_AUTH_SECRET` | Session signing secret (32+ characters) | Yes |
| `BETTER_AUTH_URL` | Public base URL of the app | Yes |
| `RESEARCH_AUTH_SECRET` | HMAC secret shared with the backend (32+ characters) | Yes |
| `FMP_BACKEND_URL` | Base URL of the FastAPI data-engine (historical name) | Yes |
| `NEXT_PUBLIC_SITE_URL` | Canonical site URL for metadata and links | Optional |
| `ALLOW_PUBLIC_SIGNUP`, `SIGNUP_ALLOWLIST`, `REQUIRE_EMAIL_VERIFICATION` | Sign-up policy (closed by default in production) | Optional |
| `FINNHUB_API_KEY` | Quotes, profiles and news | Optional |
| `SMTP_USER`, `SMTP_PASS`, `ACCESS_REQUEST_NOTIFY_EMAIL` | Access-request notification email | Optional |

### Backend variables (`data-engine`)

| Variable | Purpose | Required |
| --- | --- | --- |
| `APP_ENV` | `local`, `test` or `production`; production enables strict validation | Yes |
| `DATABASE_URL` | PostgreSQL connection (SQLite is rejected in production) | Production |
| `RESEARCH_AUTH_SECRET` | HMAC secret shared with the frontend | Production |
| `CORS_ORIGINS` | Allowed origins (`*` is rejected) | Production |
| `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `MINIO_BUCKET` | Object storage for document originals | Production |
| `REDIS_URL` | Job queues and cache | Production |
| `WORKERS_ENABLED` | Enables background workers | Optional |
| `SEC_USER_AGENT` | Contact string sent to SEC EDGAR, as SEC's fair-access policy requires | Recommended |
| `QDRANT_URL`, `VECTOR_STORE`, `CAVAAI_ENABLE_VECTOR_INGEST`, `CAVAAI_ENABLE_VECTOR_SEARCH`, `CAVAAI_ENABLE_VECTOR_CHAT` | Vector RAG | Optional (ingest opt-in; search no longer gates chat retrieval; `KNOWLEDGE_RAG_ENABLED=false` is the knowledge kill-switch) |
| `KNOWLEDGE_RAG_ENABLED` | Knowledge RAG service; on by default (`true`; set `false` to disable, API returns 503) | Optional |
| `EXPERT_TEAM_ENABLED` | Multi-expert review in Cerebro; off by default (`false`) | Optional |
| `LLM_ENABLED`, `LLM_PROVIDER` | Enable and select the LLM provider (`disabled` turns it off) | Optional |
| `OPENCODE_GO_API_KEY`, `OPENCODE_GO_MODEL`, `OPENCODE_GO_REASONING_EFFORT` | Default LLM provider | Optional |
| `FINNHUB_API_KEY`, `FMP_API_KEY`, `FRED_API_KEY`, `NEWSAPI_KEY`, `MARKETAUX_API_KEY`, `ALPHA_VANTAGE_API_KEY` | Optional data providers | Optional |
| `IBKR_FLEX_TOKEN`, `IBKR_FLEX_QUERY_ID` | Interactive Brokers Flex import | Optional |
| `TELEGRAM_ENABLED`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME`, `TELEGRAM_CHAT_ID`, `TELEGRAM_LINK_SECRET` | Telegram alerts and linking (`TELEGRAM_BOT_USERNAME` is public, not a secret) | Optional |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`, `SMTP_SSL` | Outbound email for alerts, including DCA signals | Optional |

The complete list, including LLM fallbacks, observability and data-retention settings, is in the example files. LLM-specific variables are documented in [docs/AI_PROVIDER_STRATEGY.md](docs/AI_PROVIDER_STRATEGY.md).

## Data sources

The source integrations below have different access conditions and limits. Verify the current operator terms and your plan before enabling a provider; this table is not a pricing guarantee.

| Source | Used for | Access | Licensing notes |
| --- | --- | --- | --- |
| SEC EDGAR | XBRL company facts, 10-K/10-Q/20-F/40-F filings, Form 4 | Free, no key | US public data. Fair-access policy: identify yourself with `SEC_USER_AGENT` and respect rate limits. |
| ESEF via filings.xbrl.org | Structured financials for European issuers (local snapshot covers IBEX constituents) | Free, no key | Filings remain the issuers' documents; review filings.xbrl.org's terms. |
| Yahoo Finance | Index levels, quote fallback, complementary fundamentals | Free, no key | **Unofficial** endpoints with no SLA; may change or break. Data is labelled «no oficial» in the app. For personal use only. |
| Stooq | Historical prices | Free, no key | Personal use; no SLA. |
| Finnhub | Quotes, profiles, news, calendars | Free tier, key | Subject to Finnhub's free-tier terms and rate limits. |
| Financial Modeling Prep | Profiles, dividends, splits, cross-checks of SEC figures | Optional free tier, key | Disabled unless `FMP_API_KEY` is set. |
| FRED | Macro series (CPI, unemployment, rates) | Free key | FRED terms of use; some series carry third-party copyright. |
| ECB | Official euro reference exchange rates (FX and tax report) | Free, no key | ECB statistical data, free reuse with attribution. |
| Damodaran Online | Equity risk premium and WACC inputs | Free | Public academic datasets. |
| Nasdaq calendar | Earnings and dividend dates | Free, no key | Unofficial public endpoint. |

LLM-written text can still contain incorrect claims. Use the stored evidence, audit results and deterministic calculation traces when reviewing an analysis.

## Testing and quality gates

Commands below describe checks to run, not a current pass count. Local unit tests, browser tests, deployed smoke tests and provider checks cover different boundaries. A green subset does not certify the full app.

The same gates run locally and in CI ([AGENTS.md](AGENTS.md), [docs/QUALITY_GATES.md](docs/QUALITY_GATES.md)).

Backend, from `data-engine/`:

```bash
uv sync --frozen --extra test --extra dev --no-install-project
ruff check .
pyright                                   # 0 errors required
APP_ENV=test pytest -q -p no:warnings
python scripts/run_valuation_evals.py     # also run_llm_evals.py, run_ingest_evals.py, run_rag_evals.py
```

Frontend, from the repository root:

```bash
npm run lint
npm run typecheck
npm run test:unit                         # Vitest + Testing Library
npm run test:e2e                          # Playwright (starts the servers it needs)
npm run test:e2e:flows                   # Browser user flows (docs: docs/FRONTEND_TESTS.md)
```

The OpenAPI client must not drift from the backend:

```bash
npm run generate:openapi
git diff --exit-code -- data-engine/openapi.json lib/research/openapi.generated.ts
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) also checks dependency parity, auth-store smoke tests, evals for RAG, valuation, LLM layers and ingestion, Postgres migration round trips with a single Alembic head, supply-chain audits, and API and browser end-to-end tests, all behind one required `CI gate` check. Coverage, CodeQL, Gitleaks and SBOM scanning run as separate workflows. Coverage details: [docs/COVERAGE.md](docs/COVERAGE.md).

## Quality gates at a glance

The gates are fail-closed and deterministic: no gate depends on LLM sampling, and a number that cannot be measured is a failure, not a pass. Full definitions, datasets and runners: [docs/QUALITY_GATES.md](docs/QUALITY_GATES.md). Last published measurement: **2 October 2026** (CI run [37031348481](https://github.com/nicogarrr/GerarAI/actions/runs/37031348481)); the gates themselves re-run in CI on every push and PR.

| Gate | Last published value | Threshold |
| --- | ---: | ---: |
| Gated coverage (`app/**` + `alembic/**`, excl. `alembic`) | 84.27 % | ≥ 84 (ratchet per package) |
| Coverage incl. exempt `alembic` | 81.99 % | ≥ 81 |
| RAG faithfulness | 1.000 | ≥ 0.75 |
| RAG answer relevancy | 0.760 | ≥ 0.70 |
| RAG context precision | 0.866 | ≥ 0.70 |
| RAG context recall | 1.000 | ≥ 0.70 |
| RAG abstention accuracy | 1.000 | = 1.00 |
| RAG source hit rate | 1.000 | ≥ 0.90 |
| Ingest field / period / source accuracy | 1.0000 | ≥ 0.98 / 0.95 / 0.99 |
| Ingest abstention rate | 1.0000 | = 1.0 |
| Valuation engines | 989 checks, 0 failures | any failure = exit 1 |
| LLM layers | 517 checks, 0 failures | any failure = exit 1 |
| Evidence contract (`evidence.v1`) | 39 cases | any failure = exit 1 |

Note the thin margin on RAG answer relevancy (0.760 vs a 0.70 threshold) and the age of the published numbers: the golden set behind them covers 55 cases over 17 documents / 19 chunks, so it is not representative of filings or Spanish-to-English queries. The brain evals in `data-engine/evals/cerebro/` are not wired into `ci.yml` yet.

## Deployment

The repository includes the following deployment topology. It is not a statement that a particular installation is configured or healthy:

- **Frontend on Oracle Cloud** (Always Free, Ampere ARM VM) with [`docker-compose.frontend.yml`](docker-compose.frontend.yml): a standalone Next.js server behind Caddy on `gerarai.duckdns.org`, with a loopback-only host port and 1 CPU / 2 GiB limits. Runbook: [docs/frontend-oracle.md](docs/frontend-oracle.md). The Vercel configuration ([`vercel.json`](vercel.json)) stays in the repo as a fallback path; recovery runbook: [docs/RUNBOOK_VERCEL_DEPLOY_RECOVERY.md](docs/RUNBOOK_VERCEL_DEPLOY_RECOVERY.md).
- **Backend on the same Oracle VM, on its own hostname** (`BACKEND_DOMAIN` in `.env.production`, e.g. the `sslip.io` address in [`infra/caddy/Caddyfile`](infra/caddy/Caddyfile)) with [`docker-compose.prod.yml`](docker-compose.prod.yml): Caddy, PostgreSQL, Redis, Qdrant, MinIO, API, worker and scheduler, with health checks and automatic restarts. Setup: [docs/oracle-setup.md](docs/oracle-setup.md).

Operational notes:

- Migrations are always explicit (`alembic upgrade head`).
- Database ports are never exposed publicly; secrets live only in the deployment environment.
- Backups and the restore drill: [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md). Key rotation: [docs/ROTACION_CLAVES.md](docs/ROTACION_CLAVES.md).
- `render.yaml` is experimental and unsupported: it requires external Postgres, Redis, Qdrant and MinIO.

## Project structure

```text
.
├── app/            Next.js App Router pages and API routes
├── components/     UI components
├── lib/            Server actions, signed research API client, shared logic
├── hooks/          React hooks
├── types/          Shared TypeScript types
├── data-engine/    FastAPI backend: routes, services, valuation, workers, Alembic, tests, evals
├── e2e/            Playwright end-to-end specs
├── qa-e2e/         Read-only QA end-to-end suite
├── tests/          Frontend unit tests
├── scripts/        Guards, diagnostics and tooling
├── docs/           Architecture, runbooks, policies and ADRs
├── docker/, infra/ Container and infrastructure configuration
└── public/         Static assets
```

## Roadmap

- **Deployment readiness, not a completion claim**: green CI, a single Alembic head, end-to-end smoke tests and per-deployment environment checklists ([docs/RELEASE_READINESS.md](docs/RELEASE_READINESS.md)).
- Broader non-US coverage (ESEF and IFRS filers).
- Better retrieval quality for Cerebro on the knowledge library and filings.
- **Cerebro recommendations (in progress, not shipped)**: a structured recommendation view combining valuation, RAG, news, screener, portfolio, DCA, alerts, insiders and tax, with reasons, sources, confidence and risks — as research, never as financial advice.
- **Knowledge RAG enablement**: run the pilot on a real corpus, switch the knowledge RAG on, and migrate the historical MiniLM 384 library to e5-large + reranker.

See [CHANGELOG.md](CHANGELOG.md) for released changes.

## Troubleshooting

- **Port already in use (3000/8000)**: a previous run is still holding it. Stop the old `next`/`uvicorn` process (on Windows, `arrancar_gerarai.bat` frees ports 8000/3000 from orphaned processes first) and retry.
- **Backend cannot start / `alembic upgrade head` fails**: check that PostgreSQL is up and `DATABASE_URL` points at it, then re-run the migration. Never edit migration history by hand; a single Alembic head is a CI gate.
- **Frontend and backend disagree (401/403 on `/api/*`)**: `RESEARCH_AUTH_SECRET` must be identical in the root `.env` and in `data-engine/.env`. The HMAC window is 300 seconds, so a clock far out of sync also fails.
- **Chat unavailable / `/health/ready` returns 503**: the LLM provider is not configured (`LLM_ENABLED=false` or `LLM_PROVIDER=disabled` disables chat by design). Set `OPENCODE_GO_API_KEY` (or another provider) and restart the backend.
- **Knowledge chat returns 503**: the knowledge RAG service is off by default (`KNOWLEDGE_RAG_ENABLED=false`). The doctrine library chat is a separate path; see [Knowledge library and RAG](#knowledge-library-and-rag-what-is-actually-indexed).
- **Empty search or missing vectors after a fresh install**: Qdrant is a rebuildable index. Rebuild it from Postgres (`RAGIndex().rebuild_tenant`) rather than deleting the Postgres data.
- **Object storage errors after switching MinIO → Garage**: changing the store requires the documented migration in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), not just a diagram or config edit.
- **CI fails in 1–4 seconds on every job**: that pattern points at infrastructure (runner/billing), not at the change in the PR. Check the Actions billing/status page and the failing run's first log lines before changing code.
- **A thesis shows no valuation**: check the publication gate — a thesis asserting a publishable valuation needs a current publishable model, otherwise it is held with values `null` and rating `insufficient_data`.

## FAQ

- **Is GerarAI financial advice?** No. It is a personal research tool. **Not financial advice.** See the [disclaimer](#disclaimer).
- **Does it place trades automatically?** No. IBKR Flex is an import/reconciliation path, paper trading is simulated, and there is no order-entry interface.
- **What language is the app in?** The interface is Spanish (es-ES); code, APIs and this README are in English. A historical Spanish README lives in [docs/README.es.md](docs/README.es.md) — it is a snapshot, not the current reference (for example, it still describes Vercel as the frontend deployment path; production is Oracle Cloud, see [Deployment](#deployment)).
- **How much does it cost to run?** The design targets €0 LLM models and free data tiers, but free tiers, subscriptions and self-hosting are different cost models and no preset guarantees a zero bill.
- **Where does the data come from?** SEC EDGAR, ESEF, Finnhub, Yahoo, FRED, ECB and other sources listed in [Data sources](#data-sources). Every figure should carry its source; missing data is shown as unavailable, never invented.
- **Can I run it without any API keys?** Yes, locally with the minimal configuration above: SEC/Yahoo/Stooq data works without keys, but quotes/news are thinner and Cerebro chat stays disabled until an LLM provider is configured.
- **Why do some theses have no published valuation?** Either the valuation model is not publishable for that company, or the thesis is held by the publication gate. See [Theses](#theses).

## Contributing

Contributions follow [CONTRIBUTING.md](CONTRIBUTING.md): small, single-topic pull requests, green CI and no secrets in commits. Automated agents should also read [AGENTS.md](AGENTS.md).

## Security

Please do not open public issues for vulnerabilities. Report them privately as described in [SECURITY.md](SECURITY.md).

## License

Copyright © 2025 Nicolás Iglesias García. Licensed under the [GNU Affero General Public License v3.0](LICENSE). If you run a modified version as a network service, the AGPL requires you to make its source available to its users.

The README images in `docs/images/readme/` were framed following [Stageshow](https://github.com/benjitaylor/skills/tree/main/stageshow) by Benji Taylor (MIT License); no Stageshow brand icons or third-party artwork are included.

A historical Spanish README is kept in [docs/README.es.md](docs/README.es.md); it is not the current setup or capability reference. It still describes Vercel as the frontend deployment path, while the current production frontend runs on Oracle Cloud (see [Deployment](#deployment)).

## Disclaimer

GerarAI is a personal research tool. Nothing it shows is financial, investment, legal or tax advice. Market data may be delayed, incomplete or wrong depending on the provider, and AI-generated text can contain mistakes. Tax reports are drafts that must be reviewed before filing. Do your own research and consult a qualified professional before making decisions.
