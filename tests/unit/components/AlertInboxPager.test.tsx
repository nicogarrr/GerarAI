import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import AlertInboxPager from '@/components/alerts/AlertInboxPager';
import { LocaleProvider } from '@/lib/i18n/client';
import { alertsStaleUpdating, ALERTS_STALE_POLL_MAX, type AlertInboxMeta } from '@/lib/alerts/inbox';

const page: AlertInboxMeta = {
    total: 34, offset: 0, limit: 15, priorityOnly: false, asOf: null, stale: false,
    openCount: { open: 0, critical: 0, high: 0, medium: 0, low: 0, info: 0 },
};

describe('AlertInboxPager', () => {
    it('conserva el foco al paginar, impide los límites y actualizar no bloquea historial ni paginación', () => {
        const onChange = vi.fn();
        const pager = (offset: number, busy = false) => (
            <LocaleProvider locale="es">
                <AlertInboxPager page={{ ...page, offset }} busy={busy} stale={false} onChange={onChange} />
            </LocaleProvider>
        );
        const view = render(pager(0));
        const previous = screen.getByRole('button', { name: 'Página anterior de alertas' });
        const next = screen.getByRole('button', { name: 'Página siguiente de alertas' });
        expect(previous).toHaveAttribute('aria-disabled', 'true');
        fireEvent.click(previous);
        expect(onChange).not.toHaveBeenCalled();
        next.focus();
        fireEvent.click(next);
        expect(onChange).toHaveBeenCalledExactlyOnceWith(15, false);
        // Actualizando (busy): la navegación sigue viva y la petición
        // nueva sustituye a la en vuelo; antes quedaba deshabilitada
        // decenas de segundos mientras la bandeja se releía.
        view.rerender(pager(0, true));
        expect(next).toHaveFocus();
        expect(next).toHaveAttribute('aria-disabled', 'false');
        expect(next).toHaveAttribute('aria-busy', 'true');
        fireEvent.click(next);
        expect(onChange).toHaveBeenCalledTimes(2);
        expect(onChange).toHaveBeenLastCalledWith(15, false);
        const history = screen.getByRole('button', { name: 'Por revisar' });
        expect(history).not.toBeDisabled();
        view.rerender(pager(30));
        expect(next).toHaveFocus();
        expect(next).toHaveAttribute('aria-disabled', 'true');
        fireEvent.click(next);
        expect(onChange).toHaveBeenCalledTimes(2);
        fireEvent.click(previous);
        expect(onChange).toHaveBeenLastCalledWith(15, false);
    });

    it('titular accionable una sola vez y filtros sin conteo repetido', () => {
        const onChange = vi.fn();
        render(
            <LocaleProvider locale="es">
                <AlertInboxPager
                    page={{
                        ...page, total: 2272, priorityOnly: true,
                        openCount: { open: 2272, critical: 8, high: 60, medium: 900, low: 1200, info: 104 },
                    }}
                    busy={false} stale={false} onChange={onChange}
                />
            </LocaleProvider>,
        );
        // 68 por revisar encabeza; el total abierto (2.272) no asoma en
        // la vista por revisar y ningún botón repite el conteo.
        expect(screen.getByTestId('triggered-severity-summary'))
            .toHaveTextContent('Por revisar 68 (Crítica ×8 · Alta ×60)');
        expect(document.body.textContent).not.toContain('2.272');
        expect(screen.getByRole('button', { name: 'Por revisar' })).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByRole('button', { name: 'Ver historial' }));
        expect(onChange).toHaveBeenCalledExactlyOnceWith(0, false);
    });

    it('no afirma que no haya pendientes con una copia antigua, pero sí con el total vigente', () => {
        const onChange = vi.fn();
        const pager = (snapshot: AlertInboxMeta) => (
            <LocaleProvider locale="es">
                <AlertInboxPager page={snapshot} busy={false} stale={false} onChange={onChange} />
            </LocaleProvider>
        );
        const snapshot = { ...page, asOf: new Date(Date.now() - 12 * 60_000).toISOString() };
        const view = render(pager({ ...snapshot, stale: true }));
        expect(screen.queryByText(/No hay alertas por revisar/i)).not.toBeInTheDocument();
        expect(screen.getByText(/hace 12 minutos.*actualizando/)).toBeVisible();
        view.rerender(pager(snapshot));
        expect(screen.getByText(/No hay alertas por revisar/i)).toBeVisible();
    });

    it('declara el criterio de orden y fecha la copia fechada con día si no es de hoy', () => {
        render(
            <LocaleProvider locale="es">
                <AlertInboxPager
                    page={{ ...page, stale: true, asOf: '2026-12-10T22:41:00Z' }}
                    busy={false} stale={false} onChange={vi.fn()}
                />
            </LocaleProvider>,
        );
        expect(screen.getByText(/Orden:.*por severidad.*Los avisos de la misma empresa van juntos/)).toBeVisible();
        // 10 dic 23:41 en Madrid: con día, no solo la hora.
        expect(screen.getByText(/10 dic.*23:41.*actualizando/)).toBeVisible();
    });

    it('la frescura se declara por edad, no solo por hora', () => {
        const onChange = vi.fn();
        render(
            <LocaleProvider locale="es">
                <AlertInboxPager
                    page={{ ...page, priorityOnly: true, stale: true, asOf: new Date(Date.now() - 12 * 60_000).toISOString() }}
                    busy={true} stale={false} onChange={onChange}
                />
            </LocaleProvider>,
        );
        expect(screen.getByText(/hace 12 minutos.*actualizando/)).toBeVisible();
        // Y actualizar no bloquea: historial y paginación siguen vivos.
        const history = screen.getByRole('button', { name: 'Ver historial' });
        expect(history).toHaveAttribute('aria-busy', 'true');
        expect(history).not.toBeDisabled();
        fireEvent.click(history);
        expect(onChange).toHaveBeenCalledExactlyOnceWith(0, false);
    });

    it('agotado el sondeo ya no promete «actualizando…»: fecha a secas y reintento de la misma página', () => {
        // El tope acota el sondeo; pasado ese punto nadie refresca, así
        // que la etiqueta no puede seguir diciendo «actualizando…».
        expect(alertsStaleUpdating(ALERTS_STALE_POLL_MAX - 1)).toBe(true);
        expect(alertsStaleUpdating(ALERTS_STALE_POLL_MAX)).toBe(false);
        const onChange = vi.fn();
        render(
            <LocaleProvider locale="es">
                <AlertInboxPager
                    page={{ ...page, offset: 15, stale: true, asOf: new Date(Date.now() - 12 * 60_000).toISOString(), openCount: { open: 20, critical: 1, high: 0, medium: 0, low: 19, info: 0 } }}
                    busy={false} stale={false} updating={false} onChange={onChange}
                />
            </LocaleProvider>,
        );
        expect(screen.getByRole('status')).toHaveTextContent(/hace 12 minutos/);
        expect(document.body.textContent).not.toContain('actualizando');
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(onChange).toHaveBeenCalledExactlyOnceWith(15, false);
    });
});
