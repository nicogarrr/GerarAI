# GerarAI — English summary

<p><img src="docs/images/gerarai-logo.png" alt="GerarAI" width="220" /></p>

**Investment research that keeps company evidence, valuation, versioned theses and portfolio decisions together.**

The full documentation is in Spanish: [README.md](README.md). The app interface is Spanish (es-ES) with English (en) at translation-key parity; code and APIs are in English.

> **Status:** v0.7.0 in production at [gerarai.duckdns.org](https://gerarai.duckdns.org) (access by request). Last updated: 12 December 2026.
> **Not financial advice.**

## What it is

GerarAI is an investor's memory for every horizon — intraday, short, medium or long term — built for Spanish retail investors: what you own and what it is worth (one figure, reconciled across every screen), why you own it (a narrative, evidence-backed thesis with bottlenecks, milestones and invalidation rules), and what you must declare (Spanish IRPF draft with FIFO, the two-month rule and ECB exchange rates).

Principles: every figure carries provenance (official, inferred or unavailable), deterministic numbers with generative prose kept separate, and closed alerts that only reopen on new evidence. The horizon profile only adjusts defaults (chart range, alert type, review cadence) and hides no modules; data carries each source's delay and licence, with every price timestamped — prices are never presented as real-time without a licence for it.

## Highlights

- **Portfolio that reconciles**: broker-statement and screenshot import with preview, reconciliation and idempotent confirmation; Excel/CSV/JSON export that ties to the cent.
- **Living theses**: narrative, complete theses (company introduction, history, management, current situation with news woven in, scenarios, risks, decision) as PDFs with exact citations; milestones tracked automatically against news and filings.
- **Cerebro copilot**: cited answers grounded in your portfolio, theses and knowledge library, deterministic tools, an expert panel whose verdict persists, and honest degradation when the LLM provider quota runs out. Bring your own key.
- **Valuation**: deterministic engines per company type with calculation traces and publishable-fair-value gates; plain-language company pages with a glossary.
- **Watchlist, screener, alerts, DCA signals**, options education and Public Deals (merger-arbitrage cash deals from EDGAR) behind flags that ship off by default.
- **Spanish tax engine**: fail-closed FIFO across brokers, dividends, double-taxation treaties, Modelo 720 draft and a PDF report for your accountant. Drafts, not filings.

## Stack and quick start

Next.js 16 + React 19 frontend; FastAPI + SQLAlchemy + Alembic backend (`data-engine/`, Python 3.12); PostgreSQL as source of truth, Redis/Dramatiq workers, Qdrant vector index, Garage/MinIO object storage, Better Auth on MongoDB.

```bash
git clone https://github.com/nicogarrr/GerarAI.git
cd GerarAI
cp docker.env.example .env        # fill in the keys you need
docker compose up --build
docker compose exec backend python -m alembic upgrade head
docker compose exec backend python -m app.seed
```

Open <http://localhost:3000>. Configuration, data sources and licensing notes, testing gates and deployment are documented in the [Spanish README](README.md#configuración) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Declared limits

LLM answers depend on provider quota; several features ship behind flags that are off by default; Yahoo data is unofficial and personal-use only, and showing live quotes or option chains to third parties needs a verified display licence; tax outputs are drafts over imported data only. No billing is enabled.

## Contributing, security, licence

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) (report vulnerabilities privately). Copyright © 2025 Nicolás Iglesias García, licensed under the [GNU Affero General Public License v3.0](LICENSE).

## Disclaimer

GerarAI is a personal research tool. Nothing it shows is financial, investment, legal or tax advice. Market data may be delayed, incomplete or wrong, and AI-generated text can contain mistakes. Do your own research and consult a qualified professional before making decisions.
