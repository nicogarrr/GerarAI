import { fireEvent, render, screen, cleanup } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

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

const setup = (alerts: Alert[], overrides: Record<string, unknown> = {}) => {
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
    render(<AlertsList {...props} />);
    return actions;
};

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe('AlertsList en lote (A13-F2a)', () => {
    it('50 por página: 12 reglas caben en una sola página', () => {
        const alerts = Array.from({ length: 12 }, (_, i) => mk(`a${i}`, `S${i}`));
        setup(alerts);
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
