import { render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: async () => null }));

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import type { LiveMarketsResult, LiveQuote } from '@/lib/market/live-quotes';

const quote = (symbol: string, changePercent: number | null): LiveQuote => ({
    symbol,
    nameKey: 'gspc',
    kind: 'indice',
    unit: 'index',
    decimals: 2,
    price: 100,
    change: 0,
    changePercent,
    timestamp: 1_762_000_000,
    currency: 'USD',
    session: 'regular',
    exchangeName: null,
    instrumentType: null,
});

const panel = (quotes: LiveQuote[]): LiveMarketsResult => ({
    fetchedAt: 1_762_000_000_000,
    groups: [{ key: 'indice', quotes }],
});

describe('tono de la variación en Mercados en directo', () => {
    it('lo que se verá como «0,00 %» va neutro; desde 0,005 lleva tono; sin dato, neutro', () => {
        // El panel solo pinta los specs fijos del grupo: se usan símbolos reales.
        const { container } = render(
            <LiveMarketsPanel
                initial={panel([quote('^GSPC', 0.004), quote('^IXIC', 0.005), quote('^DJI', -0.005), quote('^RUT', null), quote('^VIX', 2.5)])}
            />,
        );

        // La celda de variación es la única con pl-2; otras columnas también usan grises.
        expect(container.querySelectorAll('td.pl-2.text-gray-500')).toHaveLength(2);
        expect(container.querySelectorAll('td.pl-2.text-good')).toHaveLength(1);
        // DJI en negativo y VIX en positivo: subir la volatilidad es
        // riesgo, así que el VIX lleva tono malo, no verde.
        expect(container.querySelectorAll('td.pl-2.text-bad')).toHaveLength(2);
    });
});
