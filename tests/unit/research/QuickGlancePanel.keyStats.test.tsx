import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Server component asíncrono (getT lee la cookie de locale).
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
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
        expect(screen.getByText('1,23')).toBeVisible();
        // Filas informativas: no enlazan a ninguna sección.
        expect(screen.queryByRole('link', { name: /Beta/ })).toBeNull();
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
                market_cap: 5_200_000_000_000,
                pe_ratio: 39.4,
                eps_ttm: 8.98,
                dividend_yield: 0.0044,
                payout_ratio: 0.156,
                volume: 52_000_000,
                avg_volume: 48_000_000,
                shares_outstanding: 14_720_000_000,
            }),
        }));
        expect(screen.getByText('Capitalización')).toBeVisible();
        expect(screen.getByText('PER (TTM)')).toBeVisible();
        expect(screen.getByText('10,0x')).toBeVisible();
        // El PER lleva su fuente y su fecha: precio vivo / BPA TTM a 30 sept 2026.
        expect(screen.getByText('Precio vivo / BPA TTM · cierre 30 sept 2026')).toBeVisible();
        expect(screen.queryByText('39,4x')).toBeNull();
        expect(screen.getByText('BPA (TTM)')).toBeVisible();
        expect(screen.getByText('Rentabilidad por dividendo')).toBeVisible();
        expect(screen.getByText(/0,44\s*%/)).toBeVisible();
        // Sin DPS no hay payout canónico: el payout_ratio de Yahoo se ignora
        // y la nota queda solo con la fuente del rendimiento.
        expect(screen.getByText(/Yahoo Finance \(no oficial\)$/)).toBeVisible();
        expect(screen.queryByText(/Payout/)).toBeNull();
        expect(screen.getByText('Volumen (sesión)')).toBeVisible();
        expect(screen.getByText('Acciones en circulación')).toBeVisible();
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

    it.each([0, null, undefined])('dividend_yield %s no crea fila de dividendo', async (dividend_yield) => {
        render(await QuickGlancePanel({ ...base, keyStats: only({ dividend_yield, eps_ttm: 1 }) }));
        expect(screen.queryByText('Rentabilidad por dividendo')).toBeNull();
    });

    it('sin payout, dividend_rate y divisa crean la nota anual con importe monetario', async () => {
        render(await QuickGlancePanel({ ...base, keyStats: only({ dividend_yield: .02, payout_ratio: null, dividend_rate: 2.5 }) }));
        expect(screen.getByText(/Dividendo anual.*2,50.*US\$/)).toBeVisible();
        expect(screen.queryByText(/Payout/)).toBeNull();
    });

    it.each([null, undefined])('sin dividend_rate %s no crea nota anual', async (dividend_rate) => {
        render(await QuickGlancePanel({ ...base, keyStats: only({ dividend_yield: .02, payout_ratio: null, dividend_rate }) }));
        expect(screen.getByText('Rentabilidad por dividendo')).toBeVisible();
        expect(screen.queryByText(/Dividendo anual/)).toBeNull();
    });

    it('sin BPA canónico no usa las métricas de Yahoo como sustituto', async () => {
        render(await QuickGlancePanel({ ...base, livePrice: 100, liveCurrency: 'USD', keyStats: only({ eps_ttm: 8.98, pe_ratio: 39.4 }) }));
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
        render(await QuickGlancePanel({ ...base, currency: 'EUR', keyStats: only({ currency: null, eps_ttm: 8.98, dividend_yield: .02, dividend_rate: 1 }) }));
        expect(screen.queryByText('BPA (TTM)')).toBeNull();
        expect(screen.queryByText(/Dividendo anual/)).toBeNull();
        expect(screen.getByText('Yahoo Finance (no oficial)')).toBeVisible();
    });

    it('comparte el valor derivado solo con divisa coincidente y conserva un fallback rotulado', async () => {
        const keyStats = only({ dividend_rate: 1.2, dividend_yield: .0234, payout_ratio: .42 });
        const view = render(await QuickGlancePanel({ ...base, keyStats, livePrice: 100, liveCurrency: 'USD' }));
        expect(screen.getByText(/1,20\s*%/)).toBeVisible();
        expect(screen.queryByText(/Yahoo Finance|Payout/)).toBeNull();
        view.rerender(await QuickGlancePanel({ ...base, keyStats, livePrice: 100, liveCurrency: 'EUR' }));
        expect(screen.getByText(/2,34\s*%/)).toBeVisible();
        // Con divisa distinta no hay BPA canónico aplicable ni payout: el
        // rendimiento es el de Yahoo y la nota es el dividendo anual, nunca
        // el payout_ratio de Yahoo.
        expect(screen.getByText(/Yahoo Finance \(no oficial\)/)).toBeVisible();
        expect(screen.getByText(/Dividendo anual.*1,20.*US\$/)).toBeVisible();
        expect(screen.queryByText(/Payout/)).toBeNull();
    });

    it.each([null, undefined])('sin avg_volume %s no crea nota de media', async (avg_volume) => {
        render(await QuickGlancePanel({ ...base, keyStats: only({ volume: 10_000, avg_volume }) }));
        expect(screen.getByText('Volumen (sesión)')).toBeVisible();
        expect(screen.queryByText(/Media/)).toBeNull();
    });
});
