import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ researchRequest: vi.fn(), requireAuthenticatedUser: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }), usePathname: () => '/inicio' }));
vi.mock('@/components/HomeAttention', () => ({ default: () => null }));
vi.mock('@/lib/research/client', () => ({ researchRequest: h.researchRequest, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/cache/memoryTTL', () => ({ cachedFetch: (_k: string, fetcher: () => Promise<unknown>) => fetcher() }));
vi.mock('@/lib/cache/requestCache', () => ({ requestCache: { invalidate: vi.fn() } }));
vi.mock('@/lib/actions/alerts.actions', () => ({ getUserAlerts: async () => [], getRecentTriggeredAlerts: async () => [], getAlertInbox: async () => ({ recent: [], page: null }) }));
vi.mock('@/lib/actions/home-overview.actions', () => ({
    getHomeWatchlistPreview: async () => ({ unavailable: false, total: 0, items: [] }),
    getHomeOpportunities: async () => [],
}));
vi.mock('@/lib/portfolio/holding-signals-fetch', () => ({ fetchHoldingSignals: async () => ({ fairValues: {}, dca: null }) }));

import { GET as homePortfolioGET } from '@/app/api/home/portfolio/route';
import { GET as homeAlertsGET } from '@/app/api/home/alerts/route';
import { GET as homeWatchlistGET } from '@/app/api/home/watchlist/route';
import { NextRequest } from 'next/server';

// La primera carga pide cada sección a su route handler; aquí se llaman los
// handlers REALES contra las lecturas simuladas de arriba (mismo contrato
// {data, error} que en producción).
vi.stubGlobal('fetch', (url: RequestInfo | URL): Promise<Response> => {
    const u = String(url);
    if (u.startsWith('/api/home/portfolio')) return homePortfolioGET();
    if (u.startsWith('/api/home/alerts')) return homeAlertsGET();
    if (u.startsWith('/api/home/watchlist')) return homeWatchlistGET(new NextRequest(`http://localhost${u}`));
    return Promise.resolve(Response.json({ error: 'no encontrada' }, { status: 404 }));
});

import PersonalizedOverview from '@/components/PersonalizedOverview';
import { LocaleProvider } from '@/lib/i18n/client';

// Respuestas reales del backend (Postgres 17, 2 nov 2026): cartera vacía, una
// posición sin cotización, todo vendido, solo un dividendo y venta parcial.
const SCENARIOS = {
 "empty": {
  "summary": {
   "total_value": 0.0,
   "equity_value": 0.0,
   "cash_assets_base": 0.0,
   "margin_debt_base": 0.0,
   "cash": {
    "EUR": 0.0
   },
   "top_1_weight": 0.0,
   "top_5_weight": 0.0,
   "alerts": [],
   "status": "ok",
   "base_currency": "EUR",
   "cash_native": {},
   "missing_fx": [],
   "data_as_of": null,
   "cash_as_of": null,
   "fx_rates": [],
   "valuation_dates_differ": false,
   "valuation_hold": [],
   "provenance": {
    "source": "Base de datos de GerarAI",
    "source_kind": "internal",
    "source_url": null,
    "fetched_at": "2026-11-01T23:56:25.064291+00:00",
    "coverage": "ok",
    "note": "Calculado desde posiciones/precios/FX persistidos; cada fila upstream lleva su propia procedencia."
   }
  },
  "positions": {
   "items": [],
   "page_info": {
    "page": 1,
    "page_size": 100,
    "total_items": 0,
    "total_pages": 0,
    "has_next": false,
    "has_prev": false
   }
  }
 },
 "unquoted": {
  "summary": {
   "total_value": 50.0,
   "equity_value": 50.0,
   "cash_assets_base": 0.0,
   "margin_debt_base": 0.0,
   "cash": {
    "EUR": 0.0
   },
   "top_1_weight": 1.0,
   "top_5_weight": 1.0,
   "alerts": [
    {
     "severity": "high",
     "ticker": "ZZQX",
     "message": "ZZQX supera el 20 % de peso en la cartera",
     "metric_value": 1.0,
     "threshold": 0.2
    }
   ],
   "status": "ok",
   "base_currency": "EUR",
   "cash_native": {},
   "missing_fx": [],
   "data_as_of": "2026-01-05",
   "cash_as_of": null,
   "fx_rates": [],
   "valuation_dates_differ": false,
   "valuation_hold": [],
   "provenance": {
    "source": "Base de datos de GerarAI",
    "source_kind": "internal",
    "source_url": null,
    "fetched_at": "2026-11-01T23:56:56.146470+00:00",
    "coverage": "ok",
    "note": "Calculado desde posiciones/precios/FX persistidos; cada fila upstream lleva su propia procedencia."
   }
  },
  "positions": {
   "items": [
    {
     "ticker": "ZZQX",
     "name": "ZZQX",
     "sector": "Unknown",
     "analysis": {
      "status": "queued",
      "as_of": "2026-11-01T23:56:56.115846+00:00",
      "thesis_status": null
     },
     "quantity": 10.0,
     "average_cost": 5.0,
     "market_price": 5.0,
     "market_value": 50.0,
     "valuation_hold": null,
     "unrealized_pnl": null,
     "realized_pnl": 0.0,
     "cost_basis": 50.0,
     "as_of": "2026-01-05",
     "currency": "EUR",
     "native_currency": "EUR",
     "base_currency": "EUR",
     "market_value_native": 50.0,
     "market_value_base": 50.0,
     "cost_basis_native": 50.0,
     "cost_basis_base": 50.0,
     "unrealized_pnl_native": null,
     "unrealized_pnl_base": null,
     "realized_pnl_base": 0.0,
     "fx_rate": 1.0,
     "pnl_price_effect_base": null,
     "pnl_fx_effect_base": null,
     "source": "postgres_ledger",
     "first_buy_date": "2026-01-05",
     "holding_days": 301,
     "fiscal_bucket": "corto_plazo",
     "quote_missing": true,
     "cost_reconciliation": null
    }
   ],
   "page_info": {
    "page": 1,
    "page_size": 100,
    "total_items": 1,
    "total_pages": 1,
    "has_next": false,
    "has_prev": false
   }
  }
 },
 "sold": {
  "summary": {
   "total_value": 0.0,
   "equity_value": 0.0,
   "cash_assets_base": 0.0,
   "margin_debt_base": 0.0,
   "cash": {
    "EUR": 0.0
   },
   "top_1_weight": 0.0,
   "top_5_weight": 0.0,
   "alerts": [],
   "status": "ok",
   "base_currency": "EUR",
   "cash_native": {},
   "missing_fx": [],
   "data_as_of": null,
   "cash_as_of": null,
   "fx_rates": [],
   "valuation_dates_differ": false,
   "valuation_hold": [],
   "provenance": {
    "source": "Base de datos de GerarAI",
    "source_kind": "internal",
    "source_url": null,
    "fetched_at": "2026-11-01T23:56:56.286965+00:00",
    "coverage": "ok",
    "note": "Calculado desde posiciones/precios/FX persistidos; cada fila upstream lleva su propia procedencia."
   }
  },
  "positions": {
   "items": [],
   "page_info": {
    "page": 1,
    "page_size": 100,
    "total_items": 0,
    "total_pages": 0,
    "has_next": false,
    "has_prev": false
   }
  }
 },
 "dividend_only": {
  "summary": {
   "total_value": 0.0,
   "equity_value": 0.0,
   "cash_assets_base": 0.0,
   "margin_debt_base": 0.0,
   "cash": {
    "EUR": 0.0
   },
   "top_1_weight": 0.0,
   "top_5_weight": 0.0,
   "alerts": [],
   "status": "ok",
   "base_currency": "EUR",
   "cash_native": {},
   "missing_fx": [],
   "data_as_of": null,
   "cash_as_of": null,
   "fx_rates": [],
   "valuation_dates_differ": false,
   "valuation_hold": [],
   "provenance": {
    "source": "Base de datos de GerarAI",
    "source_kind": "internal",
    "source_url": null,
    "fetched_at": "2026-11-01T23:56:56.379306+00:00",
    "coverage": "ok",
    "note": "Calculado desde posiciones/precios/FX persistidos; cada fila upstream lleva su propia procedencia."
   }
  },
  "positions": {
   "items": [],
   "page_info": {
    "page": 1,
    "page_size": 100,
    "total_items": 0,
    "total_pages": 0,
    "has_next": false,
    "has_prev": false
   }
  }
 },
 "partial_sold": {
  "summary": {
   "total_value": 42.0,
   "equity_value": 42.0,
   "cash_assets_base": 0.0,
   "margin_debt_base": 0.0,
   "cash": {
    "EUR": 0.0
   },
   "top_1_weight": 1.0,
   "top_5_weight": 1.0,
   "alerts": [
    {
     "severity": "high",
     "ticker": "ZZQX",
     "message": "ZZQX supera el 20 % de peso en la cartera",
     "metric_value": 1.0,
     "threshold": 0.2
    }
   ],
   "status": "ok",
   "base_currency": "EUR",
   "cash_native": {},
   "missing_fx": [],
   "data_as_of": "2026-02-05",
   "cash_as_of": null,
   "fx_rates": [],
   "valuation_dates_differ": false,
   "valuation_hold": [],
   "provenance": {
    "source": "Base de datos de GerarAI",
    "source_kind": "internal",
    "source_url": null,
    "fetched_at": "2026-11-01T23:56:56.643002+00:00",
    "coverage": "ok",
    "note": "Calculado desde posiciones/precios/FX persistidos; cada fila upstream lleva su propia procedencia."
   }
  },
  "positions": {
   "items": [
    {
     "ticker": "ZZQX",
     "name": "ZZQX",
     "sector": "Unknown",
     "analysis": {
      "status": "queued",
      "as_of": "2026-11-01T23:56:56.603564+00:00",
      "thesis_status": null
     },
     "quantity": 6.0,
     "average_cost": 5.0,
     "market_price": 7.0,
     "market_value": 42.0,
     "valuation_hold": null,
     "unrealized_pnl": null,
     "realized_pnl": 8.0,
     "cost_basis": 30.0,
     "as_of": "2026-02-05",
     "currency": "EUR",
     "native_currency": "EUR",
     "base_currency": "EUR",
     "market_value_native": 42.0,
     "market_value_base": 42.0,
     "cost_basis_native": 30.0,
     "cost_basis_base": 30.0,
     "unrealized_pnl_native": null,
     "unrealized_pnl_base": null,
     "realized_pnl_base": 8.0,
     "fx_rate": 1.0,
     "pnl_price_effect_base": null,
     "pnl_fx_effect_base": null,
     "source": "postgres_ledger",
     "first_buy_date": "2026-01-05",
     "holding_days": 301,
     "fiscal_bucket": "corto_plazo",
     "quote_missing": true,
     "cost_reconciliation": null
    }
   ],
   "page_info": {
    "page": 1,
    "page_size": 100,
    "total_items": 1,
    "total_pages": 1,
    "has_next": false,
    "has_prev": false
   }
  }
 }
} as const;
type Name = keyof typeof SCENARIOS;

// Vista completa serializada (todos los bloques visibles), para los tests
// que ejercitan bloques que el layout por defecto oculta a propósito.
const COMPLETE_LAYOUT = 'v1:completa:tmpsalcwon:';

async function renderHome(name: Name, locale: 'es' | 'en', overrides?: {
    items?: Record<string, unknown>[];
    summary?: Record<string, unknown>;
}, initialLayout?: string) {
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
    h.researchRequest.mockImplementation(async (path: string) => {
        if (path.startsWith('/api/portfolio/positions')) {
            const page = SCENARIOS[name].positions;
            return overrides?.items
                ? { ...page, items: overrides.items, page_info: { ...page.page_info, total_items: overrides.items.length } }
                : page;
        }
        if (path === '/api/portfolio/summary') return { ...SCENARIOS[name].summary, ...overrides?.summary };
        if (path === '/api/portfolio/tearsheet') return { performance: { mwrr_xirr: null, start_date: null, end_date: null } };
        throw new Error(`sin datos para ${path}`);
    });
    const view = render(<LocaleProvider locale={locale}><PersonalizedOverview userId="u1" initialLayout={initialLayout ?? null} /></LocaleProvider>);
    await waitFor(() => expect(screen.queryAllByText(/Cargando|Loading/u)).toHaveLength(0));
    await waitFor(() => expect(view.container.querySelector('[aria-busy="true"]')).toBeNull());
    return (view.container.textContent ?? '').replace(/\s+/g, ' ');
}

describe('inicio en estados límite (datos reales del backend)', () => {
    beforeEach(() => { vi.clearAllMocks(); window.localStorage.clear(); });

    it.each(['empty', 'unquoted', 'sold', 'dividend_only', 'partial_sold'] as const)('%s: sin valores rotos en castellano ni en inglés', async (name) => {
        for (const locale of ['es', 'en'] as const) {
            const text = await renderHome(name, locale);
            expect(text).not.toMatch(/NaN|undefined|Infinity|\[object|\+0,00|\+0\.00/);
        }
    });

    it.each(['empty', 'sold', 'dividend_only'] as const)('%s: sin posiciones abiertas, primeros pasos', async (name) => {
        // El layout por defecto oculta onboarding y watchlist (diseño); quien
        // prueba esos bloques pasa un layout explícito que los muestra.
        const text = await renderHome(name, 'es', undefined, COMPLETE_LAYOUT);
        expect(text).toContain('Primeros pasos');
        expect(text).not.toContain('Rentabilidad (MWRR/XIRR)');
    });

    it.each(['unquoted', 'partial_sold'] as const)('%s: sin cotización dice eso, no que falte la base de coste', async (name) => {
        const es = await renderHome(name, 'es');
        expect(es).toContain('Rentabilidad (MWRR/XIRR)—'); // sin XIRR calculable: hueco, nunca ganancia/coste
        expect(es).toContain('Todavía no hay cotización de tus posiciones');
        expect(es).toContain(name === 'unquoted' ? '50,00 €' : '42,00 €');
        expect(screen.getByTestId('home-holding-grid')).toHaveTextContent('ZZQX');
        expect(es).toContain(name === 'unquoted' ? 'Última operación: 5,00 €' : 'Última operación: 7,00 €');
        expect(es).not.toContain('por acción');
        expect(es).not.toContain('Registrar el coste');
        expect(es).not.toContain('base de coste');
        const en = await renderHome(name, 'en');
        expect(en).toContain("There's no quote for your positions yet");
        expect(en).toContain('Last trade:');
        expect(en).not.toContain('per share');
        expect(en).not.toContain('cost basis');
    });

    it('solo caja: conserva el total y la salida a cartera sin montar una rejilla vacía', async () => {
        await renderHome('empty', 'es', {
            summary: { total_value: 160, cash_assets_base: 160, cash: { EUR: 160 } },
        });
        const card = screen.getByTestId('home-portfolio-compact');
        expect(card).toHaveTextContent('160,00 €');
        expect(card.querySelector('a[href="/portfolio"]')).toHaveTextContent('Revisar tu cartera');
        expect(screen.queryByTestId('home-holding-grid')).not.toBeInTheDocument();
        expect(screen.queryByTestId('home-portfolio-no-quote')).not.toBeInTheDocument();
    });

    it('IAW-06: un resumen viejo en localStorage con la estimación agregada no se pinta (+50 % viejo → +10 % canónico)', async () => {
        // Caché escrita por una build anterior: totalGainPercent incluía la
        // estimación last_sell. Inicio deriva el % de las filas (insight),
        // nunca del precalculado del snapshot.
        const real = { ...SCENARIOS.unquoted.positions.items[0], ticker: 'REAL', quote_missing: false,
            market_price: 11, market_value: 110, market_value_native: 110, market_value_base: 110,
            average_cost: 10, cost_basis: 100, cost_basis_base: 100, unrealized_pnl: 10,
            unrealized_pnl_base: 10, unrealized_pnl_native: 10 };
        const est = { ...SCENARIOS.partial_sold.positions.items[0], ticker: 'EST',
            pnl_basis: 'last_sell', mark_date: '2026-02-05',
            cost_basis: 100, cost_basis_base: 100, unrealized_pnl: 90,
            unrealized_pnl_base: 90, unrealized_pnl_native: 90 };
        // La caché guarda el CONTRATO del frontend (PortfolioSummary), no el
        // del backend: la build vieja escribió el agregado ya contaminado.
        const toHolding = (row: Record<string, unknown>) => ({
            symbol: row.ticker, quantity: row.quantity, avgPrice: row.average_cost,
            value: row.market_value_base, cost: row.cost_basis_base, gain: row.unrealized_pnl_base,
            gainPercent: row.unrealized_pnl_base !== null && row.cost_basis_base
                ? (row.unrealized_pnl_base as number) / (row.cost_basis_base as number) * 100 : null,
            currentPrice: row.market_price, nativeCurrency: 'EUR', baseCurrency: 'EUR',
            fxMissing: false, valueMissing: false, quoteMissing: row.quote_missing === true,
            pnlBasis: row.pnl_basis ?? null, markDate: row.mark_date ?? null,
        });
        const staleSummary = {
            totalValue: 152, equityValue: 152, cash: 0, baseCurrency: 'EUR',
            totalCost: 200, totalGain: 100, totalGainPercent: 50,
            holdings: [toHolding(real), toHolding(est)],
        };
        window.localStorage.setItem('gerarai:home-portfolio:u1', JSON.stringify({ summary: staleSummary, fetchedAt: '2026-12-15T20:00:00.000Z' }));
        h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
        h.researchRequest.mockImplementation(async () => { throw new Error('backend caído'); });
        const view = render(<LocaleProvider locale="es"><PersonalizedOverview userId="u1" /></LocaleProvider>);
        await waitFor(() => expect(view.container.textContent).toContain('REAL'));
        const text = (view.container.textContent ?? '').replace(/\s+/g, ' ');
        expect(text).toMatch(/\+10,00\s?%/);
        expect(text).not.toMatch(/\+50,00\s?%/);
    });

    it('distingue la estimación de última venta sin presentarla como una ganancia de la cartera', async () => {
        const sale = {
            ...SCENARIOS.partial_sold.positions.items[0],
            pnl_basis: 'last_sell', mark_date: '2026-02-05',
            unrealized_pnl: 12, unrealized_pnl_base: 12, unrealized_pnl_native: 12,
        };
        const es = await renderHome('partial_sold', 'es', { items: [sale] });
        expect(es).toContain('Rentabilidad (MWRR/XIRR)—');
        expect(es).toContain('Última venta: 7,00 €');
        expect(es).toMatch(/G\/P estimada \+40,00\s?%/);
        expect(es.match(/\+40,00\s?%/g)).toHaveLength(1);
        expect(es).toContain('Revisar la estimación de ZZQX');
        expect(es).not.toContain('Registrar el coste');
        const en = await renderHome('partial_sold', 'en', { items: [sale] });
        expect(en).toContain('Est. P/L');
        expect(en).toContain('Last sale:');
    });

    it('cuenta también la operación sin cotización fuera de los cuatro destacados; el alcance sale una sola vez', async () => {
        const base = SCENARIOS.unquoted.positions.items[0];
        const prices = ['ONE', 'TWO', 'THR', 'FOU'].map((ticker) => ({
            ...base, ticker, quote_missing: false, market_price: 6, market_value: 60,
            market_value_native: 60, market_value_base: 60, unrealized_pnl: 10,
            unrealized_pnl_base: 10, unrealized_pnl_native: 10,
        }));
        const fixture = { items: [...prices, base], summary: { total_value: 290, equity_value: 290 } };
        const es = await renderHome('unquoted', 'es', fixture);
        expect(es).toContain('290,00 €');
        expect(es).toContain('Sin cotización en 1 de 5 posiciones.');
        expect(es.match(/Mostrando 4 de 5 posiciones/g)).toHaveLength(1);
        expect(es).toContain('6,00 € por acción');
        expect(es).not.toContain('Última operación:');
        expect(es).not.toContain('ZZQX');
        expect(es).toMatch(/\+20,00\s?%/);
        const en = await renderHome('unquoted', 'en', fixture);
        expect(en).toContain('No quote for 1 of 5 positions.');
        expect(en.match(/Showing 4 of 5 positions/g)).toHaveLength(1);
    });

    it('una posición en suspensión no usa el importe guardado ni cuenta como última operación', async () => {
        const held = {
            ...SCENARIOS.unquoted.positions.items[0],
            valuation_hold: { reason: 'split', effective_date: '2026-01-05' },
        };
        const es = await renderHome('unquoted', 'es', { items: [held], summary: { total_value: 0, equity_value: 0 } });
        expect(es).not.toContain('Última operación');
        expect(es).not.toContain('5,00 €');
        expect(es).not.toContain('Todavía no hay cotización');
        expect(es).toContain('Valoración pendiente: split del 05/01/2026');
    });

    it('en inglés, el botón de la watchlist vacía también', async () => {
        const text = await renderHome('empty', 'en', undefined, COMPLETE_LAYOUT);
        expect(text).toContain('Add companies');
        expect(text).not.toContain('Añadir empresas');
    });
});
