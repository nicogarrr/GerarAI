import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ getLiveMarketGroup: vi.fn(async (): Promise<import('@/lib/market/live-quotes').LiveMarketsResult | null> => null) }));
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: mocks.getLiveMarketGroup }));

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { LIVE_INDICES, parseYahooQuote, type LiveMarketsResult, type LiveQuote, type LiveQuoteKind } from '@/lib/market/live-quotes';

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
        mocks.getLiveMarketGroup.mockReset();
        mocks.getLiveMarketGroup.mockResolvedValue(null);
        // El hash sobrevive entre pruebas (jsdom comparte window): un
        // '#accion' de la anterior montaba el panel ya en Acciones y
        // disparaba su lectura al montar, rompiendo los contadores de red.
        window.history.replaceState(null, '', '/mercados');
    });

    it('el refresco manual con exito sustituye los datos', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(panel([quote('^GSPC', { price: 200 })]));
        render(<LiveMarketsPanel initial={panel([quote('^GSPC')])} />);
        expect(screen.getByText('100,00')).toBeInTheDocument();

        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Actualizar ahora' }));
        });
        expect(screen.getByText('200,00')).toBeInTheDocument();
        expect(screen.queryByText('100,00')).not.toBeInTheDocument();
    });

    it('muestra la cotización regular cuando el proveedor fecha el postmercado en el futuro', () => {
        const spec = LIVE_INDICES.find((q) => q.symbol === '^GSPC')!;
        const regular = 1_762_000_000;
        const fetchedAt = (regular + 60) * 1000;
        const quote = parseYahooQuote(spec, {
            regularMarketPrice: 125,
            regularMarketTime: regular,
            postMarketPrice: 999,
            postMarketTime: regular + 120,
            exchangeTimezoneName: 'America/New_York',
        }, undefined, fetchedAt);
        render(<LiveMarketsPanel initial={{ ...panel([quote]), fetchedAt }} />);
        expect(screen.getByText('125,00')).toBeInTheDocument();
        expect(screen.queryByText('999,00')).not.toBeInTheDocument();
    });

    it('un refresco fallido conserva el ultimo dato bueno y lo avisa', async () => {
        render(<LiveMarketsPanel initial={panel([quote('^GSPC')])} />);

        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Actualizar ahora' }));
        });
        expect(screen.getByText('100,00')).toBeInTheDocument();
        expect(screen.getByText(/la última actualización falló/)).toBeInTheDocument();
    });

    it('una pestaña sin datos se pide bajo demanda y muestra el aviso de grupo vacio', async () => {
        render(<LiveMarketsPanel initial={panel([quote('^GSPC')])} />);

        fireEvent.mouseDown(screen.getByRole('tab', { name: 'Acciones Europa' }));
        fireEvent.click(screen.getByRole('tab', { name: 'Acciones Europa' }));
        // Solo ese grupo, una vez; el aviso llega tras el intento fallido.
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledTimes(1);
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledWith('accion', true);
        expect(await screen.findByText('No hay datos disponibles ahora. Se reintenta cada 30 segundos.')).toBeInTheDocument();
    });

    it('la caché selectiva sirve las pestañas frescas sin red al volver a ellas', async () => {
        const fresh = { ...panel([quote('^GSPC')]), fetchedAt: Date.now() };
        mocks.getLiveMarketGroup.mockResolvedValue({
            fetchedAt: Date.now(),
            groups: [{ key: 'accion', quotes: [quote('BBVA.MC', { kind: 'accion', unit: 'EUR', price: 10 })] }],
        });
        render(<LiveMarketsPanel initial={fresh} />);
        expect(mocks.getLiveMarketGroup).not.toHaveBeenCalled();

        await act(async () => {
            fireEvent.mouseDown(screen.getByRole('tab', { name: 'Acciones Europa' }));
            fireEvent.click(screen.getByRole('tab', { name: 'Acciones Europa' }));
        });
        expect(screen.getByText(/10,00/)).toBeInTheDocument();
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledTimes(1);
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledWith('accion', true);

        // Volver a Índices (fresco) y otra vez a Acciones (fresco): cero red.
        await act(async () => {
            fireEvent.mouseDown(screen.getByRole('tab', { name: 'Índices' }));
            fireEvent.click(screen.getByRole('tab', { name: 'Índices' }));
        });
        expect(screen.getByText('100,00')).toBeInTheDocument();
        await act(async () => {
            fireEvent.mouseDown(screen.getByRole('tab', { name: 'Acciones Europa' }));
            fireEvent.click(screen.getByRole('tab', { name: 'Acciones Europa' }));
        });
        expect(screen.getByText(/10,00/)).toBeInTheDocument();
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledTimes(1);
    });

    it('la fila pinta sesion, mercado, tipo, «sin hora» y N/D en el cambio', async () => {
        // Foto FRESCA: con la antigua (fetchedAt fijo de 2026-06) el panel
        // la descartaba como vieja y se quedaba en «Cargando…».
        const { container } = render(
            <LiveMarketsPanel
                initial={{ ...panel([
                    quote('^GSPC', { session: 'pre', exchangeName: 'NYSE', instrumentType: 'EQUITY' }),
                    // pre/post solo se imprimen con timestamp del proveedor
                    // (regularMarketTime no acredita cierre regular).
                    quote('^IXIC', { session: 'post', timestamp: 1_762_000_000 }),
                    quote('^DJI', { timestamp: null, change: null, changePercent: null }),
                ]), fetchedAt: Date.now() }}
            />,
        );

        expect(await screen.findByText(/premercado/)).toBeInTheDocument();
        expect(container.textContent).toContain('postmercado');
        expect(container.textContent).toContain('sin hora');
        expect(container.textContent).toContain('NYSE');
        expect(container.textContent).toContain('acción');
    });

    it.each([null, -12, 1_762_000_001, Number.POSITIVE_INFINITY])('fecha del proveedor no válida (%s): precio y cambio no disponibles, sin tono direccional', async (timestamp) => {
        window.history.replaceState(null, '', '#divisa');
        const { container } = render(
            <LiveMarketsPanel
                initial={panel([
                    quote('EURUSD=X', {
                        nameKey: 'eurusdx', kind: 'divisa', unit: 'cruz', decimals: 4,
                        price: 1.0754, change: 0.0021, changePercent: 0.2, timestamp,
                    }),
                ], 'divisa')}
            />,
        );
        await act(async () => {
            fireEvent.mouseDown(screen.getByRole('tab', { name: 'Divisas' }));
            fireEvent.click(screen.getByRole('tab', { name: 'Divisas' }));
        });
        // El precio sin as-of ya se ocultaba; el +0,20 % suelto no.
        expect(container.textContent).not.toContain('1,0754');
        expect(container.textContent).not.toContain('0,20');
        const changeCell = screen.getByText(/Sin fecha del proveedor/).closest('tr')?.lastElementChild;
        expect(changeCell).toHaveTextContent(/^N\/D$/);
        expect(changeCell).toHaveClass('text-gray-500');
        expect(changeCell).not.toHaveClass('text-good');
        expect(changeCell).not.toHaveClass('text-bad');
    });

    it('con fecha válida conserva el tono direccional e invierte el del VIX', () => {
        window.history.replaceState(null, '', '#indice');
        render(<LiveMarketsPanel initial={panel([
            quote('^GSPC'),
            quote('^VIX', { nameKey: 'vix' }),
        ])} />);

        const index = screen.getByRole('row', { name: /^S&P 500/ }).lastElementChild;
        const vix = screen.getByRole('row', { name: /^VIX/ }).lastElementChild;
        expect(index).toHaveTextContent(/\+0,50\s*%/);
        expect(vix).toHaveTextContent(/\+0,50\s*%/);
        expect(index).toHaveClass('text-good');
        expect(vix).toHaveClass('text-bad');
    });

    it('con fecha válida y sin importe de cambio pinta N/D neutro', () => {
        window.history.replaceState(null, '', '#indice');
        render(<LiveMarketsPanel initial={panel([quote('^GSPC', { change: null })])} />);
        const changeCell = screen.getByRole('row', { name: /^S&P 500/ }).lastElementChild;
        expect(changeCell).toHaveTextContent(/^N\/D$/);
        expect(changeCell).toHaveClass('text-gray-500');
    });
});
