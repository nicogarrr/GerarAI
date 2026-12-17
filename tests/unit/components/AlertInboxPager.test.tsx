import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import AlertInboxPager from '@/components/alerts/AlertInboxPager';
import { LocaleProvider } from '@/lib/i18n/client';
import type { AlertInboxMeta } from '@/lib/alerts/inbox';

const page: AlertInboxMeta = {
    total: 34, offset: 0, limit: 15, priorityOnly: false, asOf: null, stale: false,
    openCount: { open: 0, critical: 0, high: 0, medium: 0, low: 0, info: 0 },
};

describe('AlertInboxPager', () => {
    it('conserva el foco al paginar e impide activar los límites o repetir una lectura en curso', () => {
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
        view.rerender(pager(0, true));
        expect(next).toHaveFocus();
        expect(next).toHaveAttribute('aria-disabled', 'true');
        fireEvent.click(next);
        expect(onChange).toHaveBeenCalledTimes(1);
        view.rerender(pager(30));
        expect(next).toHaveFocus();
        expect(next).toHaveAttribute('aria-disabled', 'true');
        fireEvent.click(next);
        expect(onChange).toHaveBeenCalledTimes(1);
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

    it('declara el criterio de orden y fecha la copia fechada con día si no es de hoy', () => {
        render(
            <LocaleProvider locale="es">
                <AlertInboxPager
                    page={{ ...page, stale: true, asOf: '2026-12-10T22:41:00Z' }}
                    busy={false} stale={false} onChange={vi.fn()}
                />
            </LocaleProvider>,
        );
        expect(screen.getByText(/Orden: severidad \(crítica primero\)/)).toBeVisible();
        // 10 dic 23:41 en Madrid: con día, no solo la hora.
        expect(screen.getByRole('status')).toHaveTextContent(/10 dic.*23:41.*actualizando/);
    });
});
