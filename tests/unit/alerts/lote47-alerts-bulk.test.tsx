import { fireEvent, render, screen, cleanup } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LocaleProvider } from '@/lib/i18n/client';
import { AlertsList } from '@/components/alerts/AlertsList';
import type { Alert } from '@/lib/actions/alerts.actions';

const mk = (id: string, symbol: string, extra: Partial<Alert> = {}): Alert => ({
    _id: id,
    symbol,
    type: 'price_above',
    condition: { operator: '>', value: 100 },
    isActive: true,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    channels: ['email'],
    triggerCount: 0,
    ...extra,
});

const setup = (alerts: Alert[], overrides: Record<string, unknown> = {}, locale: 'es' | 'en' = 'es') => {
    const actions = {
        onEdit: vi.fn(),
        onSnooze: vi.fn(),
        onReactivate: vi.fn(),
        onDelete: vi.fn(),
        onBulkSnooze: vi.fn(),
        onBulkDelete: vi.fn(),
    };
    const props = {
        alerts,
        getLabel: (a: Alert) => `${a.symbol} por encima de 100`,
        typeLabels: { price_above: 'Precio por encima', price_below: 'Precio por debajo', price_change: 'Cambio %', news: 'Noticias', earnings: 'Resultados' } as const,
        isSnoozed: (a: Alert) => a.snoozedUntil != null,
        renderDetail: (a: Alert) => <div>detalle {a.symbol}</div>,
        actions,
        busy: { snoozing: null, deleting: null },
        ...overrides,
    };
    render(<LocaleProvider locale={locale}><AlertsList {...props} /></LocaleProvider>);
    return actions;
};

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe('AlertsList en lote (A13-F2a)', () => {
    it('empieza con 10; al elegir 50, 12 reglas caben en una sola página', () => {
        const alerts = Array.from({ length: 12 }, (_, i) => mk(`a${i}`, `S${i}`));
        setup(alerts);
        expect(screen.getAllByTestId('alert-row')).toHaveLength(10);
        fireEvent.change(screen.getByRole('combobox', { name: 'Valores por página' }), { target: { value: '50' } });
        expect(screen.getAllByTestId('alert-row')).toHaveLength(12);
        expect(screen.getByTestId('alerts-showing').textContent).toBe('Filas 1-12 de 12 valores');
    });

    it('el chip «sin disparar nunca» deja solo las que no tienen lastTriggered', () => {
        setup([
            mk('a1', 'SAN'),
            mk('a2', 'ASTS', { lastTriggered: '2026-12-09T10:00:00Z' }),
            mk('a3', 'NVDA'),
        ]);
        fireEvent.click(screen.getByRole('button', { name: 'Sin disparar nunca' }));
        expect(screen.getByRole('button', { name: 'Sin disparar nunca' }).getAttribute('aria-pressed')).toBe('true');
        expect(screen.getAllByTestId('alert-row')).toHaveLength(2);
        expect(screen.queryByText('ASTS')).not.toBeInTheDocument();
    });

    it('checkbox por fila + «Pausar seleccionadas» llama al lote con las elegidas', () => {
        const actions = setup([mk('a1', 'SAN'), mk('a2', 'ASTS'), mk('a3', 'NVDA')]);
        expect(screen.queryByRole('button', { name: 'Pausar seleccionadas' })).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('checkbox', { name: 'Seleccionar alerta: SAN por encima de 100' }));
        fireEvent.click(screen.getByRole('checkbox', { name: 'Seleccionar alerta: NVDA por encima de 100' }));
        expect(screen.getByText('Seleccionadas: 2')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Pausar seleccionadas' }));
        expect(actions.onBulkSnooze).toHaveBeenCalledTimes(1);
        expect(actions.onBulkSnooze.mock.calls[0][0].map((a: Alert) => a._id)).toEqual(['a1', 'a3']);
        expect(actions.onBulkDelete).not.toHaveBeenCalled();
    });

    it('«Eliminar seleccionadas» llama al lote y «Seleccionar esta página» las marca todas', () => {
        const actions = setup([mk('a1', 'SAN'), mk('a2', 'ASTS')]);
        fireEvent.click(screen.getByRole('checkbox', { name: 'Seleccionar las alertas de esta página' }));
        expect(screen.getByText('Seleccionadas: 2')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar seleccionadas' }));
        expect(actions.onBulkDelete).toHaveBeenCalledTimes(1);
        expect(actions.onBulkDelete.mock.calls[0][0].map((a: Alert) => a._id)).toEqual(['a1', 'a2']);
    });

    it('«Eliminar seleccionadas» conserva la selección hasta confirmar (cancelar no la pierde, A14)', () => {
        const actions = setup([mk('a1', 'SAN'), mk('a2', 'ASTS')]);
        fireEvent.click(screen.getByRole('checkbox', { name: 'Seleccionar las alertas de esta página' }));
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar seleccionadas' }));
        expect(actions.onBulkDelete).toHaveBeenCalledTimes(1);
        // El gestor aún debe confirmar: la selección sigue visible.
        expect(screen.getByText('Seleccionadas: 2')).toBeInTheDocument();
    });

    it('con un lote en curso la barra anuncia el progreso n de m', () => {
        setup([mk('a1', 'SAN'), mk('a2', 'ASTS')], { busy: { snoozing: null, deleting: null, bulk: true, bulkProgress: { done: 1, total: 2 } } });
        fireEvent.click(screen.getByRole('checkbox', { name: 'Seleccionar las alertas de esta página' }));
        expect(screen.getByText('Procesando 1 de 2…')).toBeInTheDocument();
    });

    it('sin acciones en lote no hay checkboxes ni barra de lote', () => {
        setup([mk('a1', 'SAN')], { actions: { onEdit: vi.fn(), onSnooze: vi.fn(), onReactivate: vi.fn(), onDelete: vi.fn() } });
        expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
        expect(screen.queryByText('Seleccionar esta página')).not.toBeInTheDocument();
    });
});

describe('tamaño de página y grupos con listas reales simuladas', () => {
    it.each([
        ['es', 'Valores por página', 'Buscar por ticker', 'Filas 1-10 de 571 valores', '1 valor'],
        ['en', 'Tickers per page', 'Search by ticker', 'Rows 1-10 of 571 tickers', '1 ticker'],
    ] as const)('acota los controles iniciales y busca fuera de la primera página (%s)', async (locale, label, search, range, single) => {
        const alerts = Array.from({ length: 793 }, (_, i) =>
            mk(`r${i}`, `T${String(i % 571).padStart(3, '0')}`, { condition: { operator: '>', value: 100 + i } }),
        );
        setup(alerts, {}, locale);
        const size = await screen.findByRole('combobox', { name: label });
        expect(size).toHaveValue('10');
        expect(size).toHaveClass('min-h-11');
        expect(screen.getAllByTestId('alert-group')).toHaveLength(10);
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent(range);
        expect(document.querySelectorAll('button,input,select,a[href],textarea,summary').length).toBeLessThan(35);
        const input = screen.getByRole('searchbox', { name: search });
        input.focus();
        fireEvent.change(input, { target: { value: 't570' } });
        expect(input).toHaveFocus();
        expect(screen.getByTestId('alert-row')).toHaveTextContent('T570');
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent(single);
        expect(screen.queryByRole('combobox', { name: label })).not.toBeInTheDocument();
        fireEvent.change(input, { target: { value: '' } });
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent(range);
    });

    it('mantiene la primera fila visible y conserva el lote exacto al ampliar la página', () => {
        const alerts = Array.from({ length: 60 }, (_, i) => mk(`a${i}`, `S${i}`));
        const actions = setup(alerts);
        const next = screen.getByRole('button', { name: 'Página siguiente: Lista de alertas' });
        for (let i = 0; i < 3; i++) {
            next.focus();
            fireEvent.click(next);
            expect(screen.getByRole('list', { name: 'Lista de alertas' })).toHaveFocus();
        }
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent('Filas 31-40 de 60');
        fireEvent.click(screen.getByRole('checkbox', { name: 'Seleccionar las alertas de esta página' }));
        const size = screen.getByRole('combobox', { name: 'Valores por página' });
        size.focus();
        fireEvent.change(size, { target: { value: '25' } });
        expect(size).toHaveFocus();
        expect(screen.getByTestId('alerts-showing')).toHaveTextContent('Filas 26-50 de 60');
        expect(screen.getByRole('checkbox', { name: 'Seleccionar las alertas de esta página' })).toBePartiallyChecked();
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar seleccionadas' }));
        expect(actions.onBulkDelete).toHaveBeenCalledWith(alerts.slice(30, 40));
    });
});
