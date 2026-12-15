import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Server component asíncrono (getT lee la cookie de locale).
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => ({ get: () => null }) }));
vi.mock('@/lib/research/fair-value', () => ({ getCanonicalFairValue: async () => null }));

import { QuickGlancePanel } from '@/components/research/QuickGlancePanel';
import type { ResearchTtm } from '@/lib/research/ttm-display';
import type { KeyStats } from '@/lib/research/key-stats';

type Props = Parameters<typeof QuickGlancePanel>[0];
const base: Props = {
    ticker: 'TEST',
    currency: 'USD',
    model: null,
    analysts: null,
    livePrice: null,
    shareCapital: null,
    credibility: null,
    moatScore: null,
};

const ttm: ResearchTtm = {
    ticker: 'TEST', as_of: '2026-09-30', formula: 'Suma trimestral',
    metrics: [{ metric: 'eps_diluted', basis: 'TTM', provenance: 'OFICIAL', unit: 'USD/share', value: '10', period_end: '2026-09-30', label: 'BPA' }],
};

const stats = (over: Partial<KeyStats> = {}): KeyStats => ({
    symbol: 'TEST',
    adr_ratio_unknown: false,
    fetched_at: 0,
    currency: 'USD',
    range_52w: { low: 80, high: 130.5, source: 'Cierres diarios guardados en GerarAI', sessions: 250 },
    next_earnings: { date: '2026-11-12', upcoming: true, confirmed: false, source: 'Yahoo Finance (calendarEvents)' },
    ex_dividend: { date: '2026-11-05', upcoming: true, source: 'Yahoo Finance (no oficial)' },
    beta: { value: 1.234, source: 'Yahoo Finance (no oficial), beta a 5 años con datos mensuales' },
    ...over,
});

describe('QuickGlancePanel · datos clave (estilo Stock Analysis)', () => {
    it('pinta resultados, ex-dividendo, rango 52 semanas y beta con su fuente', async () => {
        render(await QuickGlancePanel({ ...base, keyStats: stats() }));
        expect(screen.getByText('Próximos resultados')).toBeVisible();
        expect(screen.getByText('12 nov 2026')).toBeVisible();
        expect(screen.getByText('Fecha estimada')).toBeVisible();
        expect(screen.getByText('Próximo ex-dividendo')).toBeVisible();
        expect(screen.getByText('5 nov 2026')).toBeVisible();
        expect(screen.getByText('Rango 52 semanas')).toBeVisible();
        expect(screen.getByText('80,00 US$ – 130,50 US$')).toBeVisible();
        expect(screen.getByText('Con los cierres diarios guardados')).toBeVisible();
        expect(screen.getByText('Beta')).toBeVisible();
        // La jerga lleva explicación en lenguaje llano (glosario, enfocable).
        // El disparador es un <button> real desde A24-2 (antes span con tabindex:
        // no recibía foco fiable al tocar en móvil); button ya es enfocable.
        expect(screen.getByText('Beta').closest('button')).not.toBeNull();
        expect(screen.getByText('1,23')).toBeVisible();
        // Filas informativas: no enlazan a ninguna sección.
        expect(screen.queryByRole('link', { name: /Beta/ })).toBeNull();
    });

    it('muestra el PER con una cotización en peniques y un BPA TTM oficial en libras', async () => {
        const london: ResearchTtm = {
            ...ttm, ticker: 'TSCO.L', metrics: [{ ...ttm.metrics[0], unit: 'GBP/share', value: '0.20' }],
        };
        render(await QuickGlancePanel({ ...base, ticker: 'TSCO.L', currency: 'GBP', liveCurrency: 'GBp',
            livePrice: 250.5, ttm: london, keyStats: stats({ currency: 'GBP' }),
            priceObservation: 'Última regular · 14 dic, 17:29 CET' }));
        expect(screen.getByText('PER (TTM)')).toBeVisible();
        expect(screen.getByText('12,5x')).toBeVisible();
        expect(screen.getByText(/BPA TTM · cierre 30 sept 2026/)).toBeVisible();
    });

    it('conserva la aclaración poscierre sin cambiar el PER ni llamarlo vivo', async () => {
        render(await QuickGlancePanel({ ...base, livePrice: 100, liveCurrency: 'USD', ttm,
            keyStats: stats(), priceObservation: 'Post-cierre · 15 dic, 01:24 CET' }));
        expect(screen.getByText('10,0x')).toBeVisible();
        expect(screen.getByText('Cotización de la ficha / BPA TTM · cierre 30 sept 2026 · Post-cierre · 15 dic, 01:24 CET')).toBeVisible();
        expect(screen.queryByText(/precio vivo/i)).not.toBeInTheDocument();
    });

    it('un ex-dividendo pasado se rotula como el último, sin etiqueta de fuente (orden 31-oct)', async () => {
        render(await QuickGlancePanel({
            ...base,
            keyStats: stats({
                ex_dividend: { date: '2026-08-11', upcoming: false, source: 'Yahoo Finance (no oficial)' },
                range_52w: { low: 1, high: 2, source: 'Yahoo Finance (no oficial), rango intradía' },
                next_earnings: null,
                beta: null,
            }),
        }));
        expect(screen.getByText('Último ex-dividendo')).toBeVisible();
        // A13 H-4: el rango de Yahoo ya no se muestra sin más: la nota dice
        // explícitamente que es de Yahoo y sin fechas de extremos. La fila
        // del ex-dividendo sigue sin etiqueta de fuente.
        expect(screen.getByText('Rango de Yahoo, sin fechas de extremos')).toBeVisible();
        expect(screen.getByText('Último ex-dividendo').closest('li')?.textContent).not.toMatch(/Yahoo/i);
        expect(screen.queryByText(/Fuente de mercado/i)).toBeNull();
        expect(screen.queryByText('Próximos resultados')).toBeNull();
        expect(screen.queryByText('Beta')).toBeNull();
    });

    it('añade tamaño, múltiplo, dividendo, volumen y acciones', async () => {
        render(await QuickGlancePanel({
            ...base,
            ttm,
            livePrice: 100,
            liveCurrency: 'USD',
            keyStats: stats({
                fetched_at: 1794733200,
                market_cap: 5_200_000_000_000,
                provider_pe_ratio: 39.4,
                provider_eps_ttm: 8.98,
                provider_dividend_yield: 0.0044,
                dividend_rate: 0.44,
                provider_payout_ratio: 0.156,
                volume: 52_000_000,
                avg_volume: 48_000_000,
                shares_outstanding: 14_720_000_000,
            }),
        }));
        expect(screen.getByText('Capitalización')).toBeVisible();
        for (const jerga of ['Capitalización', 'PER (TTM)', 'BPA (TTM)', 'Rentabilidad por dividendo']) {
            // Mismo motivo que arriba: glosario con disparador <button> (A24-2).
            expect(screen.getByText(jerga).closest('button'), jerga).not.toBeNull();
        }
        expect(screen.getByText('PER (TTM)')).toBeVisible();
        expect(screen.getByText('10,0x')).toBeVisible();
        // El PER lleva su fuente y su fecha: precio vivo / BPA TTM a 30 sept 2026.
        expect(screen.getByText('Cotización de la ficha / BPA TTM · cierre 30 sept 2026')).toBeVisible();
        expect(screen.queryByText('39,4x')).toBeNull();
        expect(screen.getByText('BPA (TTM)')).toBeVisible();
        // El BPA lleva cierre y procedencia como en el panel TTM (A15-6).
        // La etiqueta visible es la llana «oficial» (research.ttm.provOfficial);
        // el valor upstream sigue siendo OFICIAL.
        expect(screen.getByText('Cierre 30 sept 2026 · oficial')).toBeVisible();
        expect(screen.getByText('Rentabilidad por dividendo')).toBeVisible();
        expect(screen.getByText(/0,44\s*%/)).toBeVisible();
        // Payout canónico DPS/BPA TTM = 0,44/10 = 4,4 %; el provider_payout_ratio
        // de Yahoo (15,6 %) se ignora (A11/A15).
        expect(screen.getByText(/Payout 4,4\s*%/)).toBeVisible();
        expect(screen.queryByText(/15,6/)).toBeNull();
        expect(screen.getByText('Volumen (sesión)')).toBeVisible();
        expect(screen.getByText('Acciones en circulación')).toBeVisible();
        // Capitalización y acciones son de Yahoo (no oficial, caché 6 h):
        // declaran fuente como beta/rango (A15, datos-coherencia).
        expect(screen.getAllByText(/Yahoo Finance \(no oficial\) · leído/).length).toBeGreaterThanOrEqual(2);
    });

    it('capitalización canónica del backend con fuente y fecha, no Yahoo (A18)', async () => {
        render(await QuickGlancePanel({
            ...base,
            keyStats: stats({ market_cap: 123_000_000_000, market_cap_source: 'FMP_profile', market_cap_as_of: '2026-12-11' }),
        }));
        expect(screen.getByText('Capitalización')).toBeVisible();
        expect(screen.getByText(/FMP_profile · 11 dic 2026/)).toBeVisible();
    });

    it('ASTS: acciones todas las clases, diluidas aparte y base de la capitalización', async () => {
        render(await QuickGlancePanel({
            ...base,
            keyStats: stats({
                market_cap: 38_900_000_000, market_cap_source: 'FMP_profile',
                market_cap_as_of: '2026-12-11', market_cap_basis: 'vendor_reported',
                shares_outstanding: 389_000_000, shares_outstanding_basis: 'class_sum',
                shares_outstanding_as_of: '2026-08-06',
                shares_diluted: 310_000_000, shares_diluted_as_of: '2025-12-31',
            }),
        }));
        expect(screen.getByText('Acciones en circulación (todas las clases)')).toBeVisible();
        expect(screen.getByText(/Portada del último informe · 6 ago 2026/)).toBeVisible();
        expect(screen.getByText('Acciones diluidas (media)')).toBeVisible();
        expect(screen.getByText(/Media del ejercicio cerrado 31 dic 2025/)).toBeVisible();
        // La diferencia diluida/en circulación se dice con signo, no se
        // deja como un descuadre del +25,3 % sin explicar.
        expect(screen.getByText(/Frente a las en circulación: -20,3\s*%/)).toBeVisible();
        expect(screen.getByText(/base de acciones del proveedor/)).toBeVisible();
        // El recuento oficial no se rotula Yahoo.
        expect(screen.getByText('Acciones en circulación (todas las clases)').closest('li')?.textContent).not.toMatch(/Yahoo/);
    });

    it('el rango de Yahoo se rotula como tal, sin inventar fechas de extremos (A13 H-4)', async () => {
        render(await QuickGlancePanel({
            ...base,
            keyStats: stats({ range_52w: { low: 100, high: 200, source: 'Yahoo Finance (no oficial), rango intradía' }, next_earnings: null, ex_dividend: null, beta: null }),
        }));
        expect(screen.getByText('100,00 US$ – 200,00 US$')).toBeVisible();
        expect(screen.getByText('Rango de Yahoo, sin fechas de extremos')).toBeVisible();
        expect(screen.queryByText(/Mín\./)).toBeNull();
    });

    it('sin datos clave no pinta filas de relleno', async () => {
        const out = await QuickGlancePanel({ ...base, keyStats: stats({ range_52w: null, next_earnings: null, ex_dividend: null, beta: null }) });
        expect(out).toBeNull();
    });
});

describe('QuickGlancePanel: filas opcionales sin relleno', () => {
    const only = (over: Partial<KeyStats>) => stats({ range_52w: null, next_earnings: null, ex_dividend: null, beta: null, ...over });

    it.each([null, undefined])('provider_dividend_yield %s no crea fila de dividendo', async (provider_dividend_yield) => {
        render(await QuickGlancePanel({ ...base, keyStats: only({ provider_dividend_yield, provider_eps_ttm: 1 }) }));
        expect(screen.queryByText('Rentabilidad por dividendo')).toBeNull();
    });

    it('provider_dividend_yield 0 es un cero real del proveedor y se pinta como tal (A22)', async () => {
        render(await QuickGlancePanel({ ...base, keyStats: only({ provider_dividend_yield: 0, provider_eps_ttm: 1 }) }));
        expect(screen.getByText('Rentabilidad por dividendo')).toBeVisible();
        expect(screen.getByText(/0,00\s*%/)).toBeVisible();
    });

    it('sin payout, dividend_rate y divisa crean la nota anual con importe monetario', async () => {
        render(await QuickGlancePanel({ ...base, livePrice: 125, liveCurrency: 'USD', keyStats: only({ provider_dividend_yield: .02, provider_payout_ratio: null, dividend_rate: 2.5 }) }));
        expect(screen.getByText(/Dividendo anual.*2,50.*US\$/)).toBeVisible();
        expect(screen.queryByText(/Payout/)).toBeNull();
    });

    it.each([null, undefined])('sin dividend_rate %s no hay fila: el yield de Yahoo no sustituye al derivado (A11)', async (dividend_rate) => {
        render(await QuickGlancePanel({ ...base, livePrice: 125, liveCurrency: 'USD', keyStats: only({ provider_dividend_yield: .02, provider_payout_ratio: null, dividend_rate }) }));
        expect(screen.queryByText('Rentabilidad por dividendo')).toBeNull();
        expect(screen.queryByText(/Dividendo anual/)).toBeNull();
    });

    it('sin BPA canónico no usa las métricas de Yahoo como sustituto', async () => {
        render(await QuickGlancePanel({ ...base, livePrice: 100, liveCurrency: 'USD', keyStats: only({ provider_eps_ttm: 8.98, provider_pe_ratio: 39.4 }) }));
        expect(screen.queryByText('BPA (TTM)')).toBeNull();
        expect(screen.queryByText('PER (TTM)')).toBeNull();
    });

    it('con divisas distintas mantiene los datos en sus unidades y omite el PER', async () => {
        render(await QuickGlancePanel({ ...base, ttm, livePrice: 75, liveCurrency: 'EUR', keyStats: stats() }));
        expect(screen.getByText('10,00 US$')).toBeVisible();
        expect(screen.getByText('80,00 US$ – 130,50 US$')).toBeVisible();
        expect(screen.queryByText('PER (TTM)')).toBeNull();
    });

    it('sin divisa de keyStats no se inventa unidad para el DPS ni BPA desde Yahoo', async () => {
        render(await QuickGlancePanel({ ...base, currency: 'EUR', keyStats: only({ currency: null, provider_eps_ttm: 8.98, provider_dividend_yield: .02, dividend_rate: 1 }) }));
        expect(screen.queryByText('BPA (TTM)')).toBeNull();
        expect(screen.queryByText(/Dividendo anual/)).toBeNull();
        // Sin divisa del DPS no hay yield derivado ni fallback de Yahoo.
        expect(screen.queryByText('Rentabilidad por dividendo')).toBeNull();
    });

    it('yield derivado solo con divisa coincidente; sin ella no hay fila ni fallback de Yahoo (A11/A15)', async () => {
        const keyStats = only({ dividend_rate: 1.2, provider_dividend_yield: .0234, provider_payout_ratio: .42 });
        const view = render(await QuickGlancePanel({ ...base, keyStats, livePrice: 100, liveCurrency: 'USD' }));
        expect(screen.getByText(/1,20\s*%/)).toBeVisible();
        expect(screen.queryByText(/Yahoo Finance|Payout/)).toBeNull();
        view.rerender(await QuickGlancePanel({ ...base, keyStats, livePrice: 100, liveCurrency: 'EUR' }));
        // Con divisa distinta no hay yield derivado y el ratio de Yahoo
        // (2,34 %) es otra definición de otra fecha: no se pinta.
        expect(screen.queryByText('Rentabilidad por dividendo')).toBeNull();
        expect(screen.queryByText(/2,34\s*%/)).toBeNull();
        expect(screen.queryByText(/Payout/)).toBeNull();
    });

    it.each([null, undefined])('sin avg_volume %s no crea nota de media', async (avg_volume) => {
        render(await QuickGlancePanel({ ...base, keyStats: only({ volume: 10_000, avg_volume }) }));
        expect(screen.getByText('Volumen (sesión)')).toBeVisible();
        expect(screen.queryByText(/Media/)).toBeNull();
    });
});

describe('QuickGlancePanel · BPA inferido (A15-6)', () => {
    it('marca el BPA estimado (provenance INFERIDO) en su fila y en la nota del PER', async () => {
        const inferred: ResearchTtm = {
            ...ttm,
            metrics: [{ ...ttm.metrics[0], provenance: 'INFERIDO' }],
        };
        render(await QuickGlancePanel({ ...base, ttm: inferred, livePrice: 100, liveCurrency: 'USD', keyStats: stats() }));
        // La UI marca «estimado» en llano; el valor upstream sigue siendo INFERIDO.
        expect(screen.getByText('Cierre 30 sept 2026 · estimado')).toBeVisible();
        expect(screen.getByText('Cotización de la ficha / BPA TTM · cierre 30 sept 2026 · BPA estimado')).toBeVisible();
    });
});
