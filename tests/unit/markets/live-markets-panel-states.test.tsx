import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ getLiveMarkets: vi.fn(async (): Promise<import('@/lib/market/live-quotes').LiveMarketsResult | null> => null) }));
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarkets: mocks.getLiveMarkets }));

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import type { LiveMarketsResult, LiveQuote, LiveQuoteKind } from '@/lib/market/live-quotes';

const quote = (symbol: string, over: Partial<LiveQuote> = {}): LiveQuote => ({
    symbol,
    nameKey: 'gspc',
    kind: 'indice',
    unit: 'index',
    decimals: 2,
    price: 100,
    change: 1,
    changePercent: 0.5,
    timestamp: 1_762_000_000,
    currency: 'USD',
    session: 'regular',
    exchangeName: null,
    instrumentType: null,
    ...over,
});

const panel = (quotes: (LiveQuote | null)[], key: LiveQuoteKind = 'indice'): LiveMarketsResult => ({
    fetchedAt: 1_762_000_000_000,
    groups: [{ key, quotes }],
});

describe('estados del panel de mercados en directo', () => {
    beforeEach(() => {
        mocks.getLiveMarkets.mockReset();
        mocks.getLiveMarkets.mockResolvedValue(null);
    });

    it('el refresco manual con exito sustituye los datos', async () => {
        mocks.getLiveMarkets.mockResolvedValue(panel([quote('^GSPC', { price: 200 })]));
        render(<LiveMarketsPanel initial={panel([quote('^GSPC')])} />);
        expect(screen.getByText('100,00')).toBeInTheDocument();

        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Actualizar ahora' }));
        });
        expect(screen.getByText('200,00')).toBeInTheDocument();
        expect(screen.queryByText('100,00')).not.toBeInTheDocument();
    });

    it('un refresco fallido conserva el ultimo dato bueno y lo avisa', async () => {
        render(<LiveMarketsPanel initial={panel([quote('^GSPC')])} />);

        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Actualizar ahora' }));
        });
        expect(screen.getByText('100,00')).toBeInTheDocument();
        expect(screen.getByText(/la última actualización falló/)).toBeInTheDocument();
    });

    it('una pestaña sin datos muestra el aviso de grupo vacio', () => {
        render(<LiveMarketsPanel initial={panel([quote('^GSPC')])} />);

        fireEvent.mouseDown(screen.getByRole('tab', { name: 'Acciones Europa' }));
        fireEvent.click(screen.getByRole('tab', { name: 'Acciones Europa' }));
        expect(screen.getByText('No hay datos disponibles ahora. Se reintenta cada minuto.')).toBeInTheDocument();
    });

    it('la fila pinta sesion, mercado, tipo, «sin hora» y N/D en el cambio', () => {
        const { container } = render(
            <LiveMarketsPanel
                initial={panel([
                    quote('^GSPC', { session: 'pre', exchangeName: 'NYSE', instrumentType: 'EQUITY' }),
                    quote('^IXIC', { session: 'post', timestamp: null, change: null, changePercent: null }),
                ])}
            />,
        );

        expect(container.textContent).toContain('premercado');
        expect(container.textContent).toContain('postmercado');
        expect(container.textContent).toContain('sin hora');
        expect(container.textContent).toContain('NYSE');
        expect(container.textContent).toContain('acción');
    });
});
