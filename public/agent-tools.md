# GerarAI — tool description for agents and directories

- **Name:** GerarAI
- **URL:** https://gerarai.es
- **English landing:** https://gerarai.es/en
- **Public demo (no account needed):** https://gerarai.es/demo
- **Pricing:** Free beta. Access by request, approved manually in batches.
  No card required, no billing enabled.
- **Languages:** Spanish and English interface.
- **Source code:** https://github.com/nicogarrr/GerarAI (AGPL-3.0)

## What it is

GerarAI is an investment research workspace for retail investors. It keeps
company evidence, valuation, versioned investment theses and portfolio
decisions together, with every figure traceable to its document and date.
Figures are labelled by provenance (official, calculated/inferred, or
unavailable), deterministic numbers are kept separate from generative prose,
and prices are never presented as real-time without a licence for it.

## Categories

- Investment research / equity research
- Company fundamentals and SEC filings analysis
- Valuation (DCF and scenario ranges with calculation traces)
- Stock screener and competitive-moat ranking
- Portfolio tracking, watchlist and alerts
- Investment thesis tracking (versioned, checked against outcomes)
- AI research copilot with citations (bring your own key)
- Read-only public API v1, MCP server (39 read-only tools, announced per
  your key's scopes) and terminal CLI over your own account data:
  https://gerarai.es/developers — importable contract at
  https://gerarai.es/api/v1/openapi.json?format=raw
- Spanish personal tax (IRPF) draft preparation

## Connect an agent

- **MCP:** read [discovery](https://gerarai.es/.well-known/mcp.json), initialize
  with your own API key, then call `tools/list`. Use the tools returned to
  your key, not a guessed name or a list from another account.
- **CLI:** from the repository root, install with `npm install -g ./cli`.
  Run `gerarai whoami --json` with your own key supplied through
  `GERARAI_API_KEY`; check which scopes are available before querying data.
  The package is not published to npm.
- **API:** import the [public OpenAPI contract](https://gerarai.es/api/v1/openapi.json?format=raw),
  then call `GET /api/v1/me` to verify your own key and its scopes. No account
  data is available without authorization.

Keep dates, currency and sources attached to figures. Do not treat missing
data as zero, a dated close as a live quote, or demo data as current.

## Try it without an account

The public demo at https://gerarai.es/demo is a Microsoft (MSFT) research
page built only from public SEC filings: official figures with source and
date, calculated figures (FCF, margins) with their formula, and anything
that needs an account or a market-data licence — live quotes, DCF valuation,
investment thesis — explicitly marked as not included. It is sample data,
not live market data. The fuller example, with shares and sources, is at
https://gerarai.es/ejemplo.

## Who it is for

Retail investors who want their research, theses and portfolio in one
auditable place, at any horizon (intraday to long term; the horizon profile
only adjusts defaults). It has a specific fit for Spanish investors
(Spanish-language interface and an IRPF tax draft), with a full English
interface for everyone else.

## Limits and disclaimer

- Research tool, not a broker: it places no orders.
- Not financial advice (nor investment, legal or tax advice), and no
  promise of returns.
- Free beta with manual approval; several features ship behind flags that
  are off by default; LLM answers depend on provider quota.
- Market data may be delayed, incomplete or wrong; AI-generated text can
  contain mistakes. Tax outputs are drafts over imported data only.

Machine-readable version: https://gerarai.es/agent-tools.json
Agent index: https://gerarai.es/llms.txt
Full agent context (API/MCP/CLI reference): https://gerarai.es/llms-full.txt
API catalog (RFC 9727): https://gerarai.es/.well-known/api-catalog
