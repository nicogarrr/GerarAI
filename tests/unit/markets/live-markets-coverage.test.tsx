import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { LocaleProvider } from '@/lib/i18n/client';
import { LIVE_QUOTE_GROUPS, type LiveMarketsResult, type LiveQuote } from '@/lib/market/live-quotes';

const read = vi.hoisted(() => vi.fn<() => Promise<LiveMarketsResult>>());
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: read }));

// Misma fecha UTC, distinto día civil en Madrid (00:05 frente a 23:55).
const now = Date.parse('2026-07-14T22:05:00Z');
const indices = LIVE_QUOTE_GROUPS.find((g) => g.key === 'indice')!.specs;
const stock = LIVE_QUOTE_GROUPS.find((g) => g.key === 'accion')!.specs[0];
function quote(index: number, timestamp: number | null): LiveQuote {
    return {
        ...indices[index], price: 123.45, change: null, changePercent: null,
        currency: null, timestamp, session: 'regular', exchangeName: null, instrumentType: null,
    };
}
function snapshot(...quotes: (LiveQuote | null)[]): LiveMarketsResult {
    return {
        fetchedAt: now,
        groups: [
            { key: 'indice', quotes },
            { key: 'accion', quotes: [null, null] },
        ],
    };
}
function row(symbol: string) {
    return within(screen.getByText(symbol).closest('tr')!);
}
function select(name: string) {
    fireEvent.mouseDown(screen.getByRole('tab', { name }));
}

beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(now);
    read.mockReset();
});
afterEach(() => {
    cleanup();
    vi.useRealTimers();
});

describe('hora y cobertura por mercado', () => {
    it.each([
        { locale: 'es', missing: 'Sin cotización', unknown: 'sin hora', recent: 'hace 45 s', older: 'Dato del 14/07/2026' },
        { locale: 'en', missing: 'No quote', unknown: 'time unknown', recent: '45 s ago', older: 'Quote from 14/07/2026' },
    ] as const)('separa cotización antigua, sin hora y ausente de un dato reciente ($locale)', ({ locale, missing, unknown, recent, older }) => {
        render(
            <LocaleProvider locale={locale}>
                <LiveMarketsPanel initial={snapshot(
                    quote(0, now / 1000 - 45), quote(1, now / 1000 - 600), quote(2, null), null,
                )} />
            </LocaleProvider>,
        );
        const fresh = row(indices[0].symbol);
        expect(fresh.getByText(recent)).toBeInTheDocument();
        expect(fresh.queryByText(older)).toBeNull();
        const old = row(indices[1].symbol);
        expect(old.getByText(older)).toBeInTheDocument();
        // La hora del proveedor siempre va junto a su fecha de sesión:
        // «14/07/2026 · 23:55:00», nunca una hora suelta.
        expect(old.getByText(/14\/07\/2026 · 23:55:00/)).toBeInTheDocument();
        expect(row(indices[2].symbol).getByText(unknown)).toBeInTheDocument();
        expect(row(indices[3].symbol).getByText(missing)).toBeInTheDocument();
        expect(screen.getByRole('tabpanel')).not.toHaveTextContent(/mercado cerrado|market closed|delayed|retrasado/i);
        expect(screen.getByRole('tabpanel')).not.toHaveTextContent(/cada minuto|every minute/);
    });

    it('lunes antes de apertura: conserva el precio fechado del viernes, sin inferir cierre ni retraso actual', () => {
        const monday = Date.parse('2026-12-21T02:37:00Z');
        const friday = Date.parse('2026-12-18T16:35:00Z');
        vi.setSystemTime(monday);
        render(<LiveMarketsPanel initial={{ ...snapshot(quote(0, friday / 1000), null), fetchedAt: monday }} />);
        const priced = row(indices[0].symbol);
        expect(priced.getByText('Dato del 18/12/2026')).toBeInTheDocument();
        expect(priced.getByText('123,45')).toBeInTheDocument();
        expect(priced.getByText(/18\/12\/2026 · 17:35:00/)).toBeInTheDocument();
        expect(priced.queryByText(/mercado cerrado|más antiguo de lo esperado/i)).toBeNull();
        const missing = row(indices[1].symbol);
        expect(missing.getByText('Sin cotización')).toBeInTheDocument();
        expect(missing.getByText('N/D')).toBeInTheDocument();
        expect(missing.queryByText(/123,45|0,00/)).toBeNull();
        expect(read).not.toHaveBeenCalled();
    });

    it('solo identifica pre/post de una cotización fechada y no infiere cierre de la regular', () => {
        render(<LiveMarketsPanel initial={snapshot(
            { ...quote(0, now / 1000 - 45), session: 'post' },
            { ...quote(1, null), session: 'pre' },
            quote(2, now / 1000 - 600),
            { ...quote(3, now / 1000 + 1), session: 'post' },
        )} />);
        expect(row(indices[0].symbol).getByText(/postmercado/)).toBeVisible();
        expect(row(indices[1].symbol).queryByText(/premercado/)).toBeNull();
        expect(row(indices[2].symbol).queryByText(/cierre/i)).toBeNull();
        expect(row(indices[3].symbol).queryByText(/postmercado/)).toBeNull();
    });

    it('mantiene el foco y limita el aviso al panel elegido con el teclado', async () => {
        render(<LiveMarketsPanel initial={snapshot(quote(0, now / 1000 - 45))} />);
        const indicesTab = screen.getByRole('tab', { name: 'Índices' });
        const stocksTab = screen.getByRole('tab', { name: 'Acciones Europa' });
        async function press(key: string) {
            fireEvent.keyDown(document.activeElement!, { key });
            await act(async () => { await vi.advanceTimersByTimeAsync(1); });
        }
        act(() => indicesTab.focus());
        await press('ArrowRight');
        await press('ArrowRight');
        expect(stocksTab).toHaveFocus();
        expect(stocksTab).toHaveAttribute('aria-selected', 'true');
        expect(within(screen.getByRole('tabpanel')).getByRole('status')).toBeInTheDocument();
        await press('Home');
        expect(indicesTab).toHaveFocus();
        expect(indicesTab).toHaveAttribute('aria-selected', 'true');
        expect(within(screen.getByRole('tabpanel')).queryByRole('status')).toBeNull();
    });

    it('muestra la fecha al cruzar la medianoche de Madrid, sin redondear a ayer antes de hora', () => {
        const before = now - 6 * 60_000;
        vi.setSystemTime(before);
        const data = snapshot(quote(0, before / 1000));
        render(<LiveMarketsPanel initial={{ ...data, fetchedAt: before }} />);
        const old = row(indices[0].symbol);
        expect(old.queryByText(/Dato del/)).toBeNull();
        act(() => {
            vi.setSystemTime(now);
            vi.advanceTimersByTime(30_000);
        });
        expect(old.getByText('Dato del 14/07/2026')).toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent('Actualizado a las 23:59:00 (hora de Madrid) · Yahoo Finance · 14/07/2026');
    });

    it.each([0, -1, NaN, Infinity, 1e16, now / 1000 + 90])('no fecha ni inventa edad para %s', (timestamp) => {
        render(<LiveMarketsPanel initial={snapshot(quote(0, timestamp))} />);
        const result = row(indices[0].symbol);
        // Sin timestamp del proveedor (o en el futuro) no hay as-of: el
        // precio se declara N/D con su motivo, nunca como precio actual,
        // y no se inventa edad ni fecha.
        expect(result.getByText('sin hora')).toBeInTheDocument();
        expect(result.getByText('Sin fecha del proveedor: no se muestra como precio actual')).toBeInTheDocument();
        expect(result.queryByText('123,45')).toBeNull();
        expect(result.queryByText(/hace |1970/)).toBeNull();
    });

    it('no sustituye la hora de consulta desconocida por el reloj local', () => {
        const data = snapshot(quote(0, now / 1000 - 45));
        render(<LiveMarketsPanel initial={{ ...data, fetchedAt: Infinity }} />);
        expect(screen.getByRole('status')).toHaveTextContent('sin hora');
        expect(screen.queryByText(/Actualizado a las/)).toBeNull();
        expect(row(indices[0].symbol).getByText('hace 45 s')).toBeInTheDocument();
    });

    it('avisa solo en la categoría sin cotizaciones y sale de ese estado al recuperar un precio', async () => {
        const data = snapshot(quote(0, now / 1000 - 45));
        render(<LiveMarketsPanel initial={data} />);
        await act(async () => { select('Acciones Europa'); });
        const panel = () => within(screen.getByRole('tabpanel'));
        expect(panel().getByRole('status')).toHaveTextContent('No hay datos disponibles ahora.');
        expect(panel().getByText(stock.symbol)).toBeInTheDocument();
        expect(screen.queryByText(/Proveedor de cotizaciones no disponible/)).toBeNull();
        select('Índices');
        expect(panel().queryByRole('status')).toBeNull();
        read.mockResolvedValue({
            ...data,
            groups: [data.groups[0], { key: 'accion', quotes: [{ ...quote(0, now / 1000), ...stock }] }],
        });
        await act(async () => { select('Acciones Europa'); });
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Actualizar ahora' })); });
        expect(screen.getByRole('tab', { name: 'Acciones Europa', selected: true })).toBeInTheDocument();
        expect(panel().queryByRole('status')).toBeNull();
        expect(row(stock.symbol).getByText('hace 0 s')).toBeInTheDocument();
        expect(screen.getByRole('tablist', { name: 'Mercados' })).toBeInTheDocument();
    });
});
