import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { DcaSignalItem, DcaSignalsResponse } from '@/lib/dca/types';

vi.mock('@/components/watchlist/LazyDcaControls', () => ({
    LazyDcaEvaluateButton: () => <button>Ejecutar pendientes ahora</button>,
    LazyDcaHitRatesPopover: ({ symbol }: { symbol: string }) => <button aria-label={`Histórico de señales DCA de ${symbol}`}>Histórico</button>,
    LazyDcaWatchCardToggle: ({ symbol }: { symbol: string }) => <button aria-label={`Tarjeta DCA de ${symbol}`}>Tarjeta DCA</button>,
    // A20: la lista entra diferida en el panel; su comportamiento real se
    // prueba abajo montándola directa. Aquí solo su estado vacío, que es
    // lo que el panel enseña sin empresas.
    LazyDcaAlertSettingsList: ({ items }: { items: unknown[] }) => (
        items.length === 0
            ? <p>Añade empresas a la watchlist o a la cartera para consultar su histórico DCA.</p>
            : <div data-testid="dca-alert-settings-list">{items.length}</div>
    ),
}));
import DcaSignalsPanel from '@/components/watchlist/DcaSignalsPanel';
import DcaAlertSettingsList from '@/components/watchlist/DcaAlertSettingsList';

const items: DcaSignalItem[] = Array.from({ length: 12 }, (_, i) => ({
    symbol: `TEST${i}`, company_name: `Empresa ${i}`, sources: ['portfolio'], in_watchlist: false,
    in_portfolio: true, min_level_override: i === 0 ? 4 : null, effective_min_level: 2,
    alerts_on: false, state: i === 0 ? { level: 3 } as DcaSignalItem['state'] : null,
}));
const data: DcaSignalsResponse = { alerts_enabled: false, global_min_level: 2, trims_enabled: false, channels: ['in_app'], email_configured: false, signal_months: 30, zones: [], items };

describe('avisos DCA sin repetir el veredicto', () => {
    it('disclosure nativo cerrado por defecto con aviso explícito', () => {
        const { container } = render(<DcaSignalsPanel data={data} unavailable={false} />);
        const details = container.querySelector('details')!;
        expect(details.open).toBe(false);
        expect(details.querySelector('summary')).toHaveTextContent('Avisos por niveles (DCA) e histórico');
        expect(details.querySelector('summary')?.tabIndex).toBe(0);
        expect(screen.getByText(/No cambia el veredicto ni realiza órdenes/)).toBeInTheDocument();
        expect(screen.getByText(/no programan ni ejecutan aportaciones periódicas/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /Configurar avisos por niveles \(DCA\) en Ajustes/ })).toHaveAttribute('href', '/settings/dca-alertas');
        expect(container.querySelector('[data-testid="dca-level-badge"]')).toBeNull();
        expect(container.textContent).not.toContain('Leyenda de zonas DCA');
    });
    it('solo monta cinco ajustes, conserva histórico y empresas solo en cartera', () => {
        render(<DcaAlertSettingsList items={items} />);
        const list = screen.getByRole('list', { name: 'Histórico por niveles (DCA) por empresa' });
        expect(within(list).getAllByRole('listitem')).toHaveLength(5);
        expect(screen.getAllByText('en cartera')).toHaveLength(5);
        expect(screen.getByRole('button', { name: 'Histórico de señales DCA de TEST0' })).toBeInTheDocument();
        expect(screen.queryByRole('combobox')).toBeNull();
        expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getByRole('status')).toHaveTextContent('6-10 de 12 · Página 2 de 3');
        expect(screen.queryByText('TEST0')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(within(list).getAllByRole('listitem')).toHaveLength(2);
        expect(screen.getByRole('button', { name: 'Siguiente' })).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: 'Anterior' }));
        expect(screen.getByRole('status')).toHaveTextContent('Página 2 de 3');
    });
    it('acota la página si el servidor reduce la lista y no recicla ajustes entre símbolos', () => {
        const { rerender } = render(<DcaAlertSettingsList items={items} />);
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getByText('TEST5')).toBeInTheDocument();
        rerender(<DcaAlertSettingsList items={items.slice(0, 2)} />);
        expect(screen.getByRole('status')).toHaveTextContent('1-2 de 2 · Página 1 de 1');
        expect(screen.getByRole('button', { name: 'Siguiente' })).toBeDisabled();
    });
    it('una empresa por línea: símbolo, nombre, chips y estado en la misma fila, sin filas vacías', () => {
        render(<DcaAlertSettingsList items={items} />);
        const list = screen.getByRole('list', { name: 'Histórico por niveles (DCA) por empresa' });
        const rows = within(list).getAllByRole('listitem');
        // Lista compacta (decisión de diseño, 2026-11-14):
        // cada fila es UNA línea flex con altura de toque, no tres bloques
        // apilados. Las «filas vacías» de empresas sin evaluar desaparecen:
        // su estado va dicho en la propia línea.
        for (const li of rows) {
            expect(li.className).toContain('flex');
            expect(li.className).toContain('items-center');
            expect(li.className).not.toContain('space-y-2');
        }
        // Empresa evaluada (TEST0): símbolo, nombre, histórico y tarjeta en su línea.
        expect(within(rows[0]).getByText('TEST0')).toBeInTheDocument();
        expect(within(rows[0]).getByText('Empresa 0')).toBeInTheDocument();
        expect(within(rows[0]).getByRole('button', { name: 'Histórico de señales DCA de TEST0' })).toBeInTheDocument();
        expect(within(rows[0]).getByRole('button', { name: 'Tarjeta DCA de TEST0' })).toBeInTheDocument();
        // Empresa sin evaluar (TEST1): estado explícito en la línea, sin bloques extra ni tarjeta.
        expect(within(rows[1]).getByText('Sin evaluar')).toBeInTheDocument();
        expect(within(rows[1]).getByText('en cartera')).toBeInTheDocument();
        expect(within(rows[1]).queryByRole('button')).toBeNull();
    });
    it('distingue en curso, pendiente, omitido, fallo y estado desconocido sin inventar un histórico', () => {
        const changes = [
            ['running', null, 'En curso'],
            ['pending', null, 'Pendiente'],
            ['skipped', 'historia insuficiente', 'Omitido'],
            ['job_failed', 'fallo de fixture', 'Evaluación fallida'],
            ['unknown', null, 'Estado desconocido'],
        ] as const;
        const { rerender } = render(<DcaAlertSettingsList items={changes.map(([evaluation_status, evaluation_reason], i) => ({
            ...items[i], state: null, evaluation_status, evaluation_reason,
        }))} />);
        const rows = screen.getAllByRole('listitem');
        for (const [i, [, , text]] of changes.entries()) {
            expect(within(rows[i]).getByText(text)).toBeInTheDocument();
            expect(within(rows[i]).queryByRole('button')).toBeNull();
        }
        expect(screen.getByText('Omitido')).toHaveAttribute('title', 'La evaluación lo omitió: historia insuficiente.');
        expect(screen.getByText('Evaluación fallida')).toHaveAttribute('title', 'La última evaluación falló para este ticker: fallo de fixture.');
        rerender(<DcaAlertSettingsList items={items.slice(0, 1)} />);
        expect(screen.queryByText('En curso')).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Histórico de señales DCA de TEST0' })).toBeInTheDocument();
    });
    it('muestra vacío y no inventa ajustes cuando no hay datos', () => {
        const { rerender } = render(<DcaSignalsPanel data={{ ...data, items: [] }} unavailable={false} />);
        expect(screen.getByText(/Añade empresas/)).toBeInTheDocument();
        rerender(<DcaSignalsPanel data={null} unavailable />);
        expect(screen.getByTestId('dca-signals-unavailable')).toBeInTheDocument();
    });
});
