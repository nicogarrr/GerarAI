# GerarAI — English summary

<p><img src="docs/images/gerarai-logo.png" alt="GerarAI" width="220" /></p>

**Investment research that keeps company evidence, valuation, versioned theses and portfolio decisions together.**

**[Open GerarAI (`gerarai.es/inicio`)](https://gerarai.es/inicio)** · **[Landing (`gerarai.es`)](https://gerarai.es)** · **[Public demo (no account)](https://gerarai.es/demo)** · **[Developers / API](https://gerarai.es/developers)** · **[Service status](https://gerarai.es/estado)** · **[Español](README.md)**

> **Status:** `v0.8.0` in production at [gerarai.es/inicio](https://gerarai.es/inicio) (access by manual approval; free beta, no card required). Last updated: 20 December 2026. Try it without an account in the [public demo](https://gerarai.es/demo) (a Microsoft, `MSFT`, example page built from public SEC data), or see the [English landing](https://gerarai.es/en).
> **Not financial advice.**

The full documentation is in Spanish: [README.md](README.md). The app interface is Spanish (es-ES) with English (en) at translation-key parity; code and APIs are in English.

## What it is

GerarAI is an investor's memory for every horizon — intraday, short, medium or long term — built for Spanish retail investors: what you own and what it is worth (one figure, reconciled across every screen), why you own it (a narrative, evidence-backed thesis with bottlenecks, milestones and invalidation rules), and what you must declare (Spanish IRPF draft with FIFO, the two-month rule and ECB exchange rates).

Principles: every figure carries provenance (official, inferred or unavailable), deterministic numbers with generative prose kept separate, and closed alerts that only reopen on new evidence. The horizon profile only adjusts defaults (chart range, alert type, review cadence) and hides no modules; data carries each source's delay and licence, with every price timestamped — it never fakes real time: prices are never presented as real-time without a licence for it.

## Modules

| Module | What it solves |
| --- | --- |
| **Home (`Inicio`)** | Daily reconciled portfolio view, contextualised actionable alerts, thesis-milestone tracking and quick links to pending review items. |
| **Portfolio (`Cartera`)** | Multi-account, multi-currency net equity, Interactive Brokers Flex import with reconciliation and idempotent confirmation, risk, dividends, calendar and Spanish tax drafts (IRPF and Modelo 720). |
| **Research & valuation** | Company pages with filings, documents, news, deduplicated Form 4 insiders, 13F holders, deterministic valuation engines with calculation traces, validated recommendations and dated screener prices. |
| **Theses & community** | Versioned living theses with exact citations and PDF/EPUB export; upload your own thesis, adopt others into Cerebro, fork, comment, like, follow authors and opt-in public portfolios showing weights only. |
| **Cerebro & experts** | Cited answers over portfolio, theses and the knowledge library (RAG), expandable tool traces, natural-language screening and an expert panel whose verdict persists as a thesis draft. |
| **Strategy & Lab** | Factor analysis, scenarios, VaR, Monte Carlo, lookahead-free backtesting, professional score, tax optimiser, alert anomaly detection and a visible Lab surface with stated limits. |
| **Personal finances** | Expenses, income and savings under Plan with a **Sankey** cash-flow diagram and unified movement history next to the portfolio; also available as a standalone local CSV dashboard. |
| **API v1, MCP & CLI** | Read-only public API (`/api/v1/*`) with OpenAPI 3.1, MCP server (**39 tools**) with output contracts and dependency-free `@gerarai/cli` for scripts and agents. |

## New in v0.8.0

Verified summary from `v0.7.0` (`54a097fdd`, 3 Dec 2026) to `origin/main` (`ae8a47878`, 20 Dec 2026): **5,103 commits** in the full range (**4,004 first-parent**) and **48 new Alembic migrations** (`0151` to `0198`). Full PR breakdown in [CHANGELOG.md](CHANGELOG.md) (Spanish).

- **Public API v1, MCP and CLI**: read-only API with per-user scoped keys, importable OpenAPI 3.1 contract, agent discovery (`api-catalog` RFC 9727, `llms-full.txt`, `agent-tools.md`), **39-tool** MCP server with output contracts and version-pinned official thesis evidence, and `@gerarai/cli` with stable JSON errors and honest partial results.
- **Thesis community and public profiles**: multi-format thesis uploads, adoption into Cerebro with version sync and cited correction checks, editable forks, comments, likes, collections, forum notifications and opt-in public portfolios (weights only).
- **Personal finances and adaptive experience**: expenses and savings with a **Sankey** diagram under Plan, Simple / Intermediate / Expert experience levels, persistent adjustable text size, English landing (`/en`), no-account public demo (`/demo`), developers page (`/developers`) and unified service status (`/estado`).
- **Personal data sources and AI connections**: searchable encrypted catalogue of fourteen BYOK sources under Settings → Connections (with connection checks and session quotes via Alpaca and Twelve Data when your own key is set), plus one-click "Connect OpenRouter" via OAuth PKCE.
- **Data rigour, library and alerts**: deduplicated automated alerts separated from actionable rules, relevance-first library search with exact passage validation and bounded draining, Brain inference for pending thesis inputs with mandatory citations, clean official earnings-call transcript PDFs, backtest and screener safeguards against mixing price bases, and deterministic Cerebro tools for real-portfolio Sharpe ratio and European options.
- **Version alignment**: `package.json`, `package-lock.json`, `data-engine/pyproject.toml` and `data-engine/main.py` are aligned at `0.8.0`.

## Highlights

- **Portfolio that reconciles**: broker-statement and screenshot import with preview, reconciliation and idempotent confirmation; Excel/CSV/JSON export that ties to the cent.
- **Personal finances**: expenses and savings under Plan, with cash flow as a Sankey diagram (income on the left; branches to expenses, savings and investing) and the movement history next to the portfolio.
- **Living theses**: narrative, complete theses (company introduction, history, management, current situation with news woven in, scenarios, risks, decision) as PDFs/EPUBs with exact citations; milestones tracked automatically against news and filings.
- **Cerebro copilot**: cited answers grounded in your portfolio, theses and knowledge library, deterministic tools, an expert panel whose verdict persists, and honest degradation when the LLM provider quota runs out. In production Cerebro uses **OpenCode Go with DeepSeek V4.1 Flash** as its primary (chat, background, experts and theses), with OpenCode free and Gemini as free-tier backups for chat, background work, experts and narratives; if the whole chain fails the narrative is omitted and the deterministic summary remains, never a model switch without a record (the backup that answers is named in the trace); bring your own key when self-hosting, and in the app **one-click "Connect OpenRouter"** (official OAuth, no pasting a key by hand) under Settings → AI.
- **Valuation**: deterministic engines per company type with calculation traces and publishable-fair-value gates; plain-language company pages with a glossary.
- **Watchlist, screener, alerts and DCA signals**, connected to each company thesis.
- **Validated recommendations**: tracking versus SPY with 95% confidence intervals and a historical accuracy panel (sample size, distinct companies, calibration); screener prices are dated, sourced and shown on compact valuation cards. Insider Form 4 rows are deduplicated before totals and signals.
- **Quant tools and Lab**: factor analysis, scenarios, VaR, Monte Carlo, backtesting, professional score, tax optimiser and alert anomaly detection, plus a visible Lab surface for the differentiating engines with their limits stated on screen.
- **Sources with clear rights**: SEC/EDGAR, ECB, Eurostat, Treasury, Frankfurter, Bank of England and Bundesbank, with a sources panel, provider health and a rights catalogue. Sources without a verified display licence are not served to third parties.
- **Personal data sources (your own keys, optional)**: under Settings → Connections → Personal sources each workspace can store encrypted keys for fourteen data sources (FRED, EIA, Companies House, OpenFIGI, FMP, Finnhub, Tiingo, Twelve Data, Alpaca —key and secret—, Alpha Vantage, Massive, EODHD, Marketaux and Intrinio), signing up on the provider's official site and pasting the key back; without your own key the platform route stays in place. Not every source consumes the workspace key yet (Alpha Vantage, Massive, EODHD, Marketaux and Intrinio are store-only today and can be connection-checked; OpenFIGI and Tiingo rely on manual runs; Twelve Data and Alpaca feed the US company-page price in the owner's session, declaring source/feed and time, with no shared cache) and the screen itself says so per source: details in [docs/fuentes-personales.md](docs/fuentes-personales.md) (Spanish).
- **Community**: per-ticker forums with ticker autocomplete, a username chosen at sign-up and changeable in Settings when free, investor and author following, shareable lists, reputation and moderation. The **public portfolio is opt-in** (explicit permission only, signed-in members only) and shows **weights only**, never amounts or positions in euros.
- **Thesis community**: upload your own thesis (PDF, DOCX, EPUB, HTML, MD, TXT, XLSX or CSV) and publish it **private**, **public** or **paid** (author-set price; payments are prepared but do not charge today — enabling them requires a Stripe account and legal review). Adopt someone else's thesis into your Cerebro with provenance (author, publication, version), sync new versions and corrections checked against calculated data and later news with cited fragments, fork a public thesis into a private editable copy, and comment, like and follow authors. Details: [docs/COMUNIDAD_TESIS.md](docs/COMUNIDAD_TESIS.md) (Spanish).
- **Public API, MCP and CLI**: read-only **API v1** (`/api/v1/*`) with `gerar_live_…` keys created in Settings → Connections → Public API (shown once; only their hash is stored), per-block **scopes** (`research:read`, `valuation:read`, `thesis:read`, `watchlist:read`, `screener:read`, `community:read`, and `portfolio:read`, the last two only if you ask for them), optional expiry, immediate revocation, per-key rate limit (60 requests/minute by default, configurable up to 120) with `X-RateLimit-*` headers, an importable **OpenAPI 3.1** contract at [`/api/v1/openapi.json?format=raw`](https://gerarai.es/api/v1/openapi.json?format=raw) and a developers page at [gerarai.es/developers](https://gerarai.es/developers). Guide: [docs/api-publica.md](docs/api-publica.md) (Spanish). The read-only **MCP server** (`POST /api/mcp`, off by default) exposes **39 tools** — company master, structured and natural-language screener, theses, valuation, ProPicks, moat, news, watchlist, alerts, DCA, metrics and portfolio — under the same API key and scopes (only your permitted tools are announced), with one-click install for Cursor and VS Code, one command for Claude Code, and a dependency-free stdio bridge for Claude Desktop/Windsurf: [docs/MCP_SOLO_LECTURA.md](docs/MCP_SOLO_LECTURA.md) (Spanish). The **`@gerarai/cli`** (Node ≥ 20, zero dependencies) covers portfolio, watchlist, valuation, theses, community, ProPicks, moat, news, screener and alerts from the terminal with `--json` for scripts; it is **not on npm yet** and installs from this repository (`npm install -g ./cli` after cloning, or `npx --package ./cli gerarai doctor`): [cli/README.md](cli/README.md). Cerebro also parses natural-language screening ("euro banks with ROIC above 12%") into filters over recorded data, and every Cerebro answer shows a tool trace of what was called, with which arguments and what came back.
- **Experience**: accordion hub navigation, Ctrl+K global search, Ctrl+B/Cmd+B sidebar toggle, explanations behind an (i) marker next to each title, **Simple / Intermediate / Expert experience levels** chosen at onboarding and adjustable in your profile (same data, different density), **adjustable, persistent text size** (94%, 100%, 113% or 125%), Spanish UI with English at translation-key parity, and shadcn/ui + Radix + Tailwind v4 under the rules in [docs/FRONTEND_DESIGN_RULES.md](docs/FRONTEND_DESIGN_RULES.md).
- **Spanish tax engine**: fail-closed FIFO across brokers, dividends, double-taxation treaties, Modelo 720 draft and a PDF report for your accountant. Drafts, not filings.

## Stack and quick start

Next.js 16 + React 19 frontend; FastAPI + SQLAlchemy + Alembic backend (`data-engine/`, Python 3.12); PostgreSQL as source of truth, Redis/Dramatiq workers, Qdrant vector index, Better Auth on MongoDB. Local Compose stores objects in MinIO. Production stores them in Garage on Nicolás's Oracle Cloud VM. Users open the Next.js app at [gerarai.es/inicio](https://gerarai.es/inicio).

Local development is the API and the web on the host, not a production image. Maintained steps: [docs/development-setup.md](docs/development-setup.md). Production deploy: [docs/oracle-setup.md](docs/oracle-setup.md) and [docs/deployment.md](docs/deployment.md).

```bash
git clone https://github.com/nicogarrr/GerarAI.git
cd GerarAI
cp docker.env.example .env
cp .env data-engine/.env
# Replace BETTER_AUTH_SECRET and RESEARCH_AUTH_SECRET (32+ characters, same RESEARCH_AUTH_SECRET in both files).
docker compose up -d mongodb postgres redis qdrant minio
cd data-engine
uv sync --frozen --extra test --extra dev --no-install-project
source .venv/bin/activate
python -m alembic upgrade head
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

In another terminal, from the repo root: `npm ci` then `npm run dev`. Open <http://localhost:3000>. The API defaults to SQLite (`DATABASE_URL` in `docker.env.example`) unless you point `data-engine/.env` at the Postgres container. `npm run dev` calls the API at `http://localhost:8000` unless `FMP_BACKEND_URL` is set.

## Local personal finance dashboard

For monthly income, expenses and contributions from your own CSVs, use the [standalone local dashboard](docs/finanzas-local.md) (Spanish UI and guide). It does not need a GerarAI account or change the investment portfolio.

## Declared limits

LLM answers depend on provider quota; OAuth social sign-in (Google, Apple, GitHub) is prepared in code but **not active in production** (missing credentials); external alert delivery channels such as Telegram are off by default; Yahoo data is unofficial and personal-use only, and showing live quotes or option chains to third parties needs a verified display licence; tax outputs are drafts over imported data only; paid theses are prepared but do not charge today. **Beta and final app**: access is approved manually and **we will not charge during the beta** (no card; paid plans are prepared but not active). When the final app launches **it will not be open source either**, and the free beta does not promise free access forever.

## Contributing, security, licence

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) (report vulnerabilities privately). Copyright © 2025 Nicolás Iglesias García, licensed under the [GNU Affero General Public License v3.0](LICENSE). That licence covers the code published in this repository today.

## Disclaimer

GerarAI is a personal research tool. Nothing it shows is financial, investment, legal or tax advice. Market data may be delayed, incomplete or wrong, and AI-generated text can contain mistakes. Do your own research and consult a qualified professional before making decisions.
