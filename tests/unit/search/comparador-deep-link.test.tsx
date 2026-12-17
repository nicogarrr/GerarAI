import { renderToString } from 'react-dom/server';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Formatters } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';

const fetchQuotes = vi.hoisted(() => vi.fn());
const labels = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en' }));
vi.mock('@/lib/market/extended-quotes-fetch', () => ({ fetchExtendedQuotes: fetchQuotes }));
vi.mock(import('@/lib/i18n/client'), async (importOriginal) => {
    const actual = await importOriginal();
    const { createFormatters } = await import('@/lib/format');
    const es = (await import('@/lib/i18n/messages/es/researchShared.json')).default;
    const en = (await import('@/lib/i18n/messages/en/researchShared.json')).default;
    return {
        ...actual,
        useLocale: () => labels.locale,
        useT: (): TranslateFn => (key, vars) => {
            const dict = (labels.locale === 'en' ? en : es).valuationSummary;
            if (key === 'researchShared.valuationSummary.piotroskiPartialScore') return dict.piotroskiPartialScore.replace('{score}', String(vars?.score)).replace('{count}', String(vars?.count));
            if (key === 'researchShared.valuationSummary.piotroskiPartial') return dict.piotroskiPartial.replace('{count}', String(vars?.count));
            return vars?.symbol || vars?.feature ? `${key}:${vars.symbol ?? vars.feature}` : key;
        },
        // Formatters completo del contrato vigente (no solo las tres
        // funciones que este test sobrescribe para leer el precio).
        useFormat: (): Formatters => ({
            ...createFormatters(labels.locale),
            formatPercent: (value) => String(value),
            formatPrice: (value) => `price:${value}`,
            formatMarketDate: (value) => String(value),
        }),
    };
});
vi.mock('@/lib/i18n/metadata', () => ({ i18nPageMetadata: vi.fn() }));

import ComparadorPage from '@/app/(root)/comparador/page';
import { loadCompareStocks, saveCompareStocks } from '@/lib/search/saved-stocks';

const view = (symbols?: string | string[]) => ComparadorPage({ searchParams: Promise.resolve({ symbols }) });
const stockLink = (symbol: string) => screen.queryByRole('link', { name: `ui.compare.openPage:${symbol}` });

beforeEach(() => {
    labels.locale = 'es';
    localStorage.clear();
    fetchQuotes.mockReset().mockResolvedValue({});
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ data: {} }) })));
});

afterEach(() => vi.unstubAllGlobals());

describe('Comparador, enlaces de la misma ruta', () => {
    it.each([undefined, 'AAPL,MSFT'])('antes de leer la bandeja no declara vacío ni ofrece guardarla (%s)', async symbols => {
        const host = document.createElement('div');
        host.innerHTML = renderToString(await view(symbols));
        expect(host.querySelector('[role="status"][aria-busy="true"]')).toHaveTextContent('common.states.loading');
        expect(host).not.toHaveTextContent('ui.compare.empty');
        expect(host).not.toHaveTextContent('ui.compare.openSearch');
        expect(host.querySelector('table')).toBeNull();
    });

    it('la página es el destino del enlace para saltar al contenido', async () => {
        const host = document.createElement('div');
        host.innerHTML = renderToString(await view());
        expect(host.querySelectorAll('#content')).toHaveLength(1);
        expect(host.querySelector('main#content')).toHaveAttribute('tabindex', '-1');
    });

    it('tras leer una bandeja de verdad vacía ofrece la búsqueda', async () => {
        render(await view());
        expect(screen.getByText('ui.compare.empty')).toBeVisible();
        expect(screen.getByRole('button', { name: 'ui.compare.openSearch' })).toBeVisible();
        expect(screen.queryByText('common.states.loading')).not.toBeInTheDocument();
    });

    it('sin parámetro conserva la bandeja guardada al montar', async () => {
        saveCompareStocks([{ symbol: 'AAPL', name: 'Apple', exchange: 'NASDAQ', type: 'Common Stock' }]);
        render(await view());
        expect(stockLink('AAPL')).toBeVisible();
        expect(screen.queryByText('ui.compare.empty')).not.toBeInTheDocument();
    });

    it('cambia columnas, cotizaciones y bandeja al navegar a otros símbolos', async () => {
        let finishOld: (data: Record<string, { price: number }>) => void = () => undefined;
        fetchQuotes.mockImplementation((symbols: string[]) => symbols[0] === 'AAPL'
            ? new Promise((resolve) => { finishOld = resolve; })
            : Promise.resolve({ NVDA: { price: 117 }, AMD: { price: 84 } }));
        const { rerender } = render(await view('AAPL,MSFT'));
        expect(stockLink('AAPL')).toBeVisible();
        expect(fetchQuotes).toHaveBeenCalledWith(['AAPL', 'MSFT']);

        rerender(await view('NVDA,AMD'));
        expect(stockLink('AAPL')).not.toBeInTheDocument();
        expect(stockLink('NVDA')).toBeVisible();
        expect(loadCompareStocks().map(({ symbol }) => symbol)).toEqual(['NVDA', 'AMD']);
        expect(await screen.findByText('price:117')).toBeVisible();
        await act(async () => { finishOld({ AAPL: { price: 254 } }); });
        expect(screen.queryByText('price:254')).not.toBeInTheDocument();
        expect(screen.getByText('price:117')).toBeVisible();
    });

    it('no vuelve a sembrar el mismo enlace normalizado tras una edición manual', async () => {
        const { rerender } = render(await view('AAPL,MSFT'));
        fireEvent.click(screen.getByRole('button', { name: 'ui.compare.remove:AAPL' }));
        expect(stockLink('AAPL')).not.toBeInTheDocument();
        rerender(await view(['aapl', 'MSFT', 'aapl']));
        expect(stockLink('AAPL')).not.toBeInTheDocument();
        rerender(await view());
        expect(stockLink('MSFT')).toBeVisible();
        expect(loadCompareStocks().map(({ symbol }) => symbol)).toEqual(['MSFT']);
    });

    it('deja ver el precio mientras espera valoración y recupera solo la fuente que falla', async () => {
        let resolveFirst: (response: { ok: boolean }) => void = () => undefined;
        const valuation = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }));
        valuation.mockResolvedValue({ ok: true, json: async () => ({ data: { AAPL: { health: { piotroski: { score: 8, evaluated: 9 } } } } }) });
        vi.stubGlobal('fetch', valuation);
        fetchQuotes.mockResolvedValue({ AAPL: { price: 254 } });
        render(await view('AAPL,MSFT'));
        expect(await screen.findByText('price:254')).toBeVisible();
        expect(screen.getByText('ui.compare.loading')).toBeVisible();
        await act(async () => { resolveFirst({ ok: false }); });
        expect(screen.getByRole('alert')).toHaveTextContent('ui.system.unavailable:ui.compare.fairValue');
        expect(screen.getByText('price:254')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'ui.compare.retry' }));
        expect(screen.getByText('price:254')).toBeVisible();
        expect(await screen.findByText('8/9')).toBeVisible();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(fetchQuotes).toHaveBeenCalledTimes(1);
        expect(valuation).toHaveBeenCalledTimes(2);
    });

    it('conserva la valoración al fallar los precios y reintenta solo el precio', async () => {
        const valuation = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ data: { AAPL: { health: { piotroski: { score: 7, evaluated: 9 } } } } }) });
        vi.stubGlobal('fetch', valuation);
        fetchQuotes.mockRejectedValueOnce(new Error('quote transport')).mockResolvedValue({ AAPL: { price: 254 } });
        render(await view('AAPL,MSFT'));
        expect(await screen.findByText('7/9')).toBeVisible();
        expect(screen.getByRole('alert')).toHaveTextContent('ui.system.unavailable:ui.compare.price');
        fireEvent.click(screen.getByRole('button', { name: 'ui.compare.retry' }));
        expect(screen.getByText('7/9')).toBeVisible();
        expect(await screen.findByText('price:254')).toBeVisible();
        expect(valuation).toHaveBeenCalledTimes(1);
        expect(fetchQuotes).toHaveBeenCalledTimes(2);
    });

    it('mantiene el aviso conjunto si fallan ambas fuentes', async () => {
        const valuation = vi.fn().mockResolvedValue({ ok: false });
        vi.stubGlobal('fetch', valuation);
        fetchQuotes.mockRejectedValue(new Error('quote transport'));
        render(await view('AAPL,MSFT'));
        expect(await screen.findByText('ui.compare.failed')).toBeVisible();
        expect(screen.getAllByRole('button', { name: 'ui.compare.retry' })).toHaveLength(1);
    });
});

describe('Comparador: cobertura de salud financiera', () => {
    const company = (score: number | null, evaluated: number, partial: boolean) => ({
        health: { piotroski: { score, evaluated, total: 9, partial } },
        reverse_dcf: { status: 'unavailable' },
    });
    const healthRow = () => screen.getByRole('rowheader', { name: 'ui.compare.health' }).closest('tr')!;

    it('no llama mejor a una puntuación parcial por superar una completa', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({
            data: { AAPL: company(8, 8, false), MSFT: company(7, 9, false) },
        }) })));
        render(await view('AAPL,MSFT'));
        expect(await within(healthRow()).findByText('8/9 · 8/9 criterios evaluados')).toBeVisible();
        expect(within(healthRow()).getByText('7/9')).toBeVisible();
        expect(within(healthRow()).queryByText('ui.compare.best')).not.toBeInTheDocument();
    });

    it('con cobertura mixta no destaca una nota inferior como mejor', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({
            data: { AAPL: company(8, 8, true), MSFT: company(7, 9, false), NVDA: company(6, 9, false) },
        }) })));
        render(await view('AAPL,MSFT,NVDA'));
        expect(await within(healthRow()).findByText('8/9 · 8/9 criterios evaluados')).toBeVisible();
        expect(within(healthRow()).queryByText('ui.compare.best')).not.toBeInTheDocument();
    });
    it.each([
        ['es', '8/9 · 9/9 criterios evaluados', '— (4/9 puntos con datos)'],
        ['en', '8/9 · 9/9 criteria assessed', '— (4/9 points with data)'],
    ] as const)('una marca parcial explícita y una nota ausente conservan su explicación (%s)', async (locale, partialLabel, noScoreLabel) => {
        labels.locale = locale;
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({
            data: { AAPL: company(8, 9, true), MSFT: company(null, 4, false), NVDA: company(7, 9, false) },
        }) })));
        render(await view('AAPL,MSFT,NVDA'));
        expect(await within(healthRow()).findByText(partialLabel)).toBeVisible();
        expect(within(healthRow()).getByText(noScoreLabel)).toBeVisible();
        expect(within(healthRow()).queryByText('ui.compare.best')).not.toBeInTheDocument();
    });

    it('destaca la mejor nota cuando se comparan puntuaciones completas', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({
            data: { AAPL: company(8, 9, false), MSFT: company(7, 9, false) },
        }) })));
        render(await view('AAPL,MSFT'));
        const badge = await within(healthRow()).findByText('ui.compare.best');
        expect(badge.closest('td')).toHaveTextContent('8/9');
    });
});

describe('Comparador, vigencia de cotizaciones al editar la bandeja', () => {
    it('no recupera precios anteriores al volver a una selección que ya se había consultado', async () => {
        const requests: Array<(quotes: Record<string, { price: number }>) => void> = [];
        fetchQuotes.mockImplementation(() => new Promise((resolve) => { requests.push(resolve); }));
        render(await view('AAPL,MSFT'));
        await act(async () => { requests[0]({ AAPL: { price: 254 } }); });
        expect(screen.getByText('price:254')).toBeVisible();

        const original = loadCompareStocks();
        act(() => { saveCompareStocks(original.slice(0, 1)); });
        act(() => { saveCompareStocks(original); });
        expect(fetchQuotes.mock.calls.map(([symbols]) => symbols)).toEqual([
            ['AAPL', 'MSFT'], ['AAPL'], ['AAPL', 'MSFT'],
        ]);
        expect(screen.queryByText('price:254')).not.toBeInTheDocument();
        expect(screen.getByText('ui.compare.loading')).toBeVisible();

        await act(async () => { requests[1]({ AAPL: { price: 270 } }); });
        expect(screen.queryByText('price:270')).not.toBeInTheDocument();
        await act(async () => { requests[2]({ AAPL: { price: 280 } }); });
        expect(screen.getByText('price:280')).toBeVisible();
    });
});
