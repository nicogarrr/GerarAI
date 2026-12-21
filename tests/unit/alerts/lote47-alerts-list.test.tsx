import { fireEvent, render, screen, within, cleanup } from '@testing-library/react';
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
    const actions = { onEdit: vi.fn(), onSnooze: vi.fn(), onReactivate: vi.fn(), onDelete: vi.fn() };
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
afterEach(() => {
    cleanup();
    window.history.replaceState(null, '', '/');
});

describe('AlertsList (lote 47)', () => {
    it('resumen con totales y disparadas, y disparadas ordenadas primero', () => {
        setup([mk('a1', 'SAN'), mk('a2', 'ASTS', { lastTriggered: '2026-12-09T10:00:00Z' })]);
        // El desglose por origen suma el total también sin origen conocido.
        expect(screen.getByTestId('alerts-summary').textContent).toBe('2 reglas · 1 ha disparado alguna vez · 2 sin origen');
        const rows = screen.getAllByTestId('alert-row');
        expect(within(rows[0]).getByText('ASTS')).toBeTruthy();
        // Disparó en el pasado pero la última evaluación no la marca: la fila
        // dice su estado actual (Activa), no «Disparada» para siempre.
        expect(within(rows[0]).getByText('Activa')).toBeTruthy();
        expect(within(rows[1]).getByText('Activa')).toBeTruthy();
        expect(screen.getByTestId('alerts-showing').textContent).toBe('Filas 1-2 de 2 valores');
    });

    it('solo la disparada en la última evaluación lleva esa etiqueta; la pausada, la suya', () => {
        setup([
            mk('a1', 'SAN', { lastTriggered: '2026-12-09T10:00:00Z', lastResultStatus: 'triggered' }),
            mk('a2', 'ASTS', { isActive: false }),
        ]);
        const rows = screen.getAllByTestId('alert-row');
        expect(within(rows[0]).getByText('Disparada en la última evaluación')).toBeTruthy();
        expect(within(rows[1]).getByText('Pausada')).toBeTruthy();
    });

    it('el desglose por origen cuenta las reglas filtradas, como el total', () => {
        setup([
            mk('a1', 'SAN', { source: 'user' }),
            mk('a2', 'SAN', { source: 'thesis', condition: { operator: '>', value: 200 } }),
            mk('a3', 'NVDA', { source: 'thesis' }),
            mk('a4', 'ASTS', { source: 'thesis' }),
        ]);
        // El defecto «accionables» pliega las automáticas; en «Todas» el
        // desglose suma el total (1 tuya + 3 automaticas = 4).
        fireEvent.click(screen.getByRole('button', { name: 'Todas' }));
        expect(screen.getByTestId('alerts-summary').textContent)
            .toBe('4 reglas en 3 valores · 0 han disparado alguna vez · 1 tuya · 3 automáticas');
        // Buscando SAN quedan 2: el desglose baja con el filtro en vez de
        // seguir sumando las 4 de partida, y la cabecera declara el
        // filtrado Y el total global etiquetados (antes el 2 sustituía
        // al 4 y parecía que las demás reglas habían desaparecido).
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'SAN' } });
        expect(screen.getByTestId('alerts-summary').textContent)
            .toBe('2 de 4 reglas en 1 valor (con el filtro aplicado) · 0 han disparado alguna vez · 1 tuya · 1 automática');
    });

    it('el desglose por origen suma el total filtrado también con reglas sin origen', () => {
        setup([
            mk('a1', 'SAN', { source: 'user' }),
            mk('a2', 'NVDA', { source: 'thesis' }),
            mk('a3', 'ASTS'),
            mk('a4', 'MSFT'),
        ]);
        fireEvent.click(screen.getByRole('button', { name: 'Todas' }));
        // 1 tuya + 1 automática + 2 sin origen = 4, el total de cabecera.
        expect(screen.getByTestId('alerts-summary').textContent)
            .toBe('4 reglas · 0 han disparado alguna vez · 1 tuya · 1 automática · 2 sin origen');
        // Al filtrar por origen no se pinta el 0 del origen excluido.
        fireEvent.click(screen.getByRole('button', { name: 'Creadas por ti' }));
        expect(screen.getByTestId('alerts-summary').textContent)
            .toBe('1 de 4 reglas (con el filtro aplicado) · 0 han disparado alguna vez');
        fireEvent.click(screen.getByRole('button', { name: 'Automáticas' }));
        expect(screen.getByTestId('alerts-summary').textContent)
            .toBe('1 de 4 reglas (con el filtro aplicado) · 0 han disparado alguna vez');
    });

    it('chip de disparadas filtra y queda marcado; chip de silenciadas muestra las silenciadas', () => {
        setup([mk('a1', 'SAN'), mk('a2', 'ASTS', { lastTriggered: '2026-12-09T10:00:00Z' }), mk('a3', 'NVDA', { snoozedUntil: '2026-12-20T00:00:00Z' })]);
        fireEvent.click(screen.getByRole('button', { name: 'Han disparado alguna vez' }));
        expect(screen.getByRole('button', { name: 'Han disparado alguna vez' }).getAttribute('aria-pressed')).toBe('true');
        expect(screen.getAllByTestId('alert-row')).toHaveLength(1);
        expect(screen.getByText('ASTS')).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: 'Silenciadas' }));
        expect(screen.getAllByTestId('alert-row')).toHaveLength(1);
        expect(screen.getByText(/Silenciada hasta/)).toBeTruthy();
    });

    it('buscar un ticker sin coincidencias avisa y «Quitar filtros» restaura la lista', () => {
        setup([mk('a1', 'SAN')]);
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'ZZZ' } });
        expect(screen.getByText('Ninguna regla de alerta coincide con el filtro.')).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: 'Quitar filtros' }));
        expect(screen.getAllByTestId('alert-row')).toHaveLength(1);
        expect((screen.getByLabelText('Buscar por ticker') as HTMLInputElement).value).toBe('');
    });

    it('dos reglas del mismo valor se agrupan y el grupo se abre para verlas', () => {
        // Las dos ASTS difieren en el umbral: son reglas distintas, no copias
        // idénticas (esas se pliegan en una sola fila con su recuento).
        setup([mk('a1', 'ASTS'), mk('a2', 'ASTS', { lastTriggered: '2026-12-09T10:00:00Z', condition: { operator: '>', value: 200 } }), mk('a3', 'SAN')]);
        // Solo se ve la fila suelta (SAN); las 2 de ASTS esperan dentro del grupo
        expect(screen.queryAllByTestId('alert-row')).toHaveLength(1);
        const groupBtn = screen.getByRole('button', { name: 'Ver las 2 alertas de ASTS' });
        expect(groupBtn.getAttribute('aria-expanded')).toBe('false');
        fireEvent.click(groupBtn);
        expect(screen.getByRole('button', { name: 'Ver las 2 alertas de ASTS' }).getAttribute('aria-expanded')).toBe('true');
        expect(screen.getAllByTestId('alert-row')).toHaveLength(3);
    });

    it('las reglas idénticas se pliegan en una fila con su recuento', () => {
        setup([mk('a1', 'ASTS'), mk('a2', 'ASTS'), mk('a3', 'SAN')]);
        expect(screen.getAllByTestId('alert-row')).toHaveLength(2);
        expect(screen.getByText('×2 idénticas')).toBeTruthy();
        expect(screen.queryByRole('button', { name: /Ver las .* alertas de ASTS/ })).toBeNull();
    });

    it('expandir una fila muestra su detalle', () => {
        setup([mk('a1', 'SAN')]);
        const btn = screen.getByRole('button', { name: 'Ver detalle de SAN por encima de 100' });
        expect(btn.getAttribute('aria-expanded')).toBe('false');
        fireEvent.click(btn);
        expect(screen.getByText('detalle SAN')).toBeTruthy();
    });

    it('menu de fila: silenciar llama a onSnooze con la alerta y cierra el menu', () => {
        const actions = setup([mk('a1', 'SAN')]);
        fireEvent.click(screen.getByRole('button', { name: 'Acciones de SAN por encima de 100' }));
        fireEvent.click(screen.getByRole('menuitem', { name: 'Silenciar' }));
        expect(actions.onSnooze).toHaveBeenCalledWith(expect.objectContaining({ _id: 'a1' }));
        expect(screen.queryByRole('menu')).toBeNull();
    });

    it('una regla silenciada ofrece Reactivar y no Silenciar; con busy queda deshabilitado', () => {
        const actions = setup([mk('a1', 'SAN', { snoozedUntil: '2026-12-20T00:00:00Z' })], { busy: { snoozing: 'a1', deleting: null } });
        fireEvent.click(screen.getByRole('button', { name: 'Acciones de SAN por encima de 100' }));
        const item = screen.getByRole('menuitem', { name: 'Reactivar' });
        expect(item).toBeTruthy();
        expect(item).toBeDisabled();
        expect(screen.queryByRole('menuitem', { name: 'Silenciar' })).toBeNull();
        fireEvent.click(item);
        expect(actions.onReactivate).not.toHaveBeenCalled();
    });

    it('Escape cierra el menu de fila sin llamar a ninguna accion', () => {
        const actions = setup([mk('a1', 'SAN')]);
        fireEvent.click(screen.getByRole('button', { name: 'Acciones de SAN por encima de 100' }));
        expect(screen.getByRole('menu')).toBeTruthy();
        fireEvent.keyDown(document, { key: 'Escape' });
        expect(screen.queryByRole('menu')).toBeNull();
        expect(actions.onEdit).not.toHaveBeenCalled();
        expect(actions.onDelete).not.toHaveBeenCalled();
    });

    it('eliminar desde el menu llama a onDelete con la alerta', () => {
        const actions = setup([mk('a1', 'SAN')]);
        fireEvent.click(screen.getByRole('button', { name: 'Acciones de SAN por encima de 100' }));
        fireEvent.click(screen.getByRole('menuitem', { name: 'Eliminar alerta: SAN por encima de 100' }));
        expect(actions.onDelete).toHaveBeenCalledWith(expect.objectContaining({ _id: 'a1' }));
    });

    it('mousedown fuera cierra el menu de fila', () => {
        setup([mk('a1', 'SAN')]);
        fireEvent.click(screen.getByRole('button', { name: 'Acciones de SAN por encima de 100' }));
        expect(screen.getByRole('menu')).toBeTruthy();
        fireEvent.mouseDown(document.body);
        expect(screen.queryByRole('menu')).toBeNull();
    });

    it('un grupo abierto se cierra al pulsar de nuevo', () => {
        setup([mk('a1', 'ASTS'), mk('a2', 'ASTS', { condition: { operator: '>', value: 200 } })]);
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 2 alertas de ASTS' }));
        expect(screen.getAllByTestId('alert-row')).toHaveLength(2);
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 2 alertas de ASTS' }));
        expect(screen.queryAllByTestId('alert-row')).toHaveLength(0);
    });

    it('el resumen del grupo cuenta disparadas y silenciadas; dentro se expande una fila', () => {
        // Umbrales distintos: 5 reglas distintas del mismo valor (si fueran
        // idénticas se plegarían en una sola fila con su recuento).
        setup([
            mk('a1', 'ASTS'),
            mk('a2', 'ASTS', { lastTriggered: '2026-12-09T10:00:00Z', condition: { operator: '>', value: 200 } }),
            mk('a3', 'ASTS', { lastTriggered: '2026-12-08T10:00:00Z', condition: { operator: '>', value: 300 } }),
            mk('a4', 'ASTS', { snoozedUntil: '2026-12-20T00:00:00Z', condition: { operator: '>', value: 400 } }),
            mk('a5', 'ASTS', { snoozedUntil: '2026-12-21T00:00:00Z', condition: { operator: '>', value: 500 } }),
        ]);
        const group = screen.getByTestId('alert-group');
        // El resumen nombra la condición compartida antes del recuento (copia actual).
        expect(group.textContent).toMatch(/ASTS · 5.alertas · Precio por encima ×5.· 2.han disparado alguna vez · 2.silenciadas/);
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 5 alertas de ASTS' }));
        fireEvent.click(screen.getAllByRole('button', { name: /Ver detalle de ASTS/ })[0]);
        expect(screen.getByText('detalle ASTS')).toBeTruthy();
    });
});

describe('AlertsList: menu de fila con teclado (patron APG)', () => {
    it('abrir enfoca el primer item, flechas ciclan y Escape devuelve el foco al boton', () => {
        setup([mk('a1', 'SAN')]);
        const trigger = screen.getByRole('button', { name: /Opciones|Acciones|menu/i });
        fireEvent.click(trigger);
        const items = screen.getAllByRole('menuitem');
        expect(items.length).toBeGreaterThan(1);
        expect(document.activeElement).toBe(items[0]);
        fireEvent.keyDown(items[0], { key: 'ArrowDown' });
        expect(document.activeElement).toBe(items[1]);
        fireEvent.keyDown(items[1], { key: 'ArrowUp' });
        expect(document.activeElement).toBe(items[0]);
        fireEvent.keyDown(items[0], { key: 'End' });
        expect(document.activeElement).toBe(items[items.length - 1]);
        fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
        expect(screen.queryByRole('menu')).toBeNull();
        expect(document.activeElement).toBe(trigger);
    });

    it('devuelve el foco al botón de opciones antes de pedir confirmación de borrado', () => {
        const actions = setup([mk('a1', 'SAN')]);
        const trigger = screen.getByRole('button', { name: /Opciones|Acciones|menu/i });
        let focusAtDelete: Element | null = null;
        actions.onDelete.mockImplementation(() => { focusAtDelete = document.activeElement; });
        fireEvent.click(trigger);
        const item = screen.getByRole('menuitem', { name: /Eliminar/ });
        item.focus();
        fireEvent.click(item);
        expect(focusAtDelete).toBe(trigger);
        expect(screen.queryByRole('menu')).toBeNull();
    });

    it('búsqueda, filtro y despliegue viven en la URL y sobreviven a recargar', () => {
        window.history.replaceState(null, '', '/alerts?q=ASTS&filter=fired&groups=group%3AASTS&open=a2');
        setup([
            mk('a1', 'ASTS'),
            mk('a2', 'ASTS', { lastTriggered: '2026-12-09T10:00:00Z', condition: { operator: '>', value: 200 } }),
            mk('a3', 'SAN', { lastTriggered: '2026-12-09T10:00:00Z' }),
        ]);
        // Como tras recargar con esa URL: búsqueda y filtro aplicados,
        // grupo desplegado y fila abierta.
        expect((screen.getByLabelText('Buscar por ticker') as HTMLInputElement).value).toBe('ASTS');
        expect(screen.getByRole('button', { name: 'Han disparado alguna vez' }).getAttribute('aria-pressed')).toBe('true');
        expect(screen.queryByText('SAN')).toBeNull();
        expect(screen.getByText('detalle ASTS')).toBeTruthy();
        // Y al cambiar la búsqueda, la URL lo refleja sin navegar.
        fireEvent.change(screen.getByLabelText('Buscar por ticker'), { target: { value: 'SAN' } });
        expect(window.location.search).toContain('q=SAN');
        // El grupo desplegado del valor anterior no queda residual en
        // la URL: al quitar la búsqueda no debe reaparecer desplegado.
        expect(window.location.search).not.toContain('groups=');
        fireEvent.click(screen.getByRole('button', { name: 'Todas' }));
        // «Todas» ya no es el defecto: viaja explícito en la URL.
        expect(window.location.search).toContain('filter=all');
        fireEvent.click(screen.getByRole('button', { name: 'Accionables' }));
        expect(window.location.search).not.toContain('filter=');
    });
});