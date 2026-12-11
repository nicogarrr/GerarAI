import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Server component asíncrono (getT lee la cookie de locale).
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock('@/lib/research/fair-value', () => ({ getCanonicalFairValue: async () => null }));

import { QuickGlancePanel } from '@/components/research/QuickGlancePanel';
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
        expect(screen.queryByText(/Yahoo/i)).toBeNull();
        expect(screen.queryByText(/Fuente de mercado/i)).toBeNull();
        expect(screen.queryByText('Próximos resultados')).toBeNull();
        expect(screen.queryByText('Beta')).toBeNull();
    });

    it('añade tamaño, múltiplo, dividendo, volumen y acciones', async () => {
        render(await QuickGlancePanel({
            ...base,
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
        expect(screen.getByText('39,4x')).toBeVisible();
        expect(screen.getByText('BPA (TTM)')).toBeVisible();
        expect(screen.getByText('Rentabilidad por dividendo')).toBeVisible();
        expect(screen.getByText(/0,44\s*%/)).toBeVisible();
        expect(screen.getByText(/Payout 15,6\s*%/)).toBeVisible();
        expect(screen.getByText('Volumen (sesión)')).toBeVisible();
        expect(screen.getByText('Acciones en circulación')).toBeVisible();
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

    it('sin divisa no crea nota anual y BPA sale sin símbolo monetario', async () => {
        const view = render(await QuickGlancePanel({ ...base, currency: null, keyStats: only({ currency: null, dividend_yield: .02, payout_ratio: null, dividend_rate: 2.5, eps_ttm: 8.98 }) }));
        expect(screen.getByText('BPA (TTM)')).toBeVisible();
        expect(screen.getByText('8,98')).toBeVisible();
        expect(screen.queryByText(/Dividendo anual/)).toBeNull();
        expect(view.container.textContent).not.toMatch(/US\$|EUR|USD|€/);
    });

    it('con divisa BPA usa precio monetario y no un número sin unidad', async () => {
        render(await QuickGlancePanel({ ...base, currency: 'EUR', keyStats: only({ currency: 'USD', eps_ttm: 8.98 }) }));
        expect(screen.getByText('8,98 US$')).toBeVisible();
        expect(screen.queryByText('8,98')).toBeNull();
    });

    it('sin divisa de keyStats el BPA conserva su salida pero el DPS no usa la divisa de la ficha', async () => {
        render(await QuickGlancePanel({ ...base, currency: 'EUR', keyStats: only({ currency: null, eps_ttm: 8.98, dividend_yield: .02, dividend_rate: 1 }) }));
        expect(screen.getByText('8,98 €')).toBeVisible();
        expect(screen.queryByText(/Dividendo anual/)).toBeNull();
        expect(screen.getByText('Yahoo Finance (no oficial)')).toBeVisible();
    });

    it('comparte el valor derivado solo con divisa coincidente y conserva un fallback rotulado', async () => {
        const keyStats = only({ dividend_rate: 1.2, dividend_yield: .0234 });
        const view = render(await QuickGlancePanel({ ...base, keyStats, livePrice: 100, liveCurrency: 'USD' }));
        expect(screen.getByText(/1,20\s*%/)).toBeVisible();
        expect(screen.queryByText('Yahoo Finance (no oficial)')).toBeNull();
        view.rerender(await QuickGlancePanel({ ...base, keyStats, livePrice: 100, liveCurrency: 'EUR' }));
        expect(screen.getByText(/2,34\s*%/)).toBeVisible();
        expect(screen.getByText(/Yahoo Finance/)).toBeVisible();
    });

    it.each([null, undefined])('sin avg_volume %s no crea nota de media', async (avg_volume) => {
        render(await QuickGlancePanel({ ...base, keyStats: only({ volume: 10_000, avg_volume }) }));
        expect(screen.getByText('Volumen (sesión)')).toBeVisible();
        expect(screen.queryByText(/Media/)).toBeNull();
    });
});
