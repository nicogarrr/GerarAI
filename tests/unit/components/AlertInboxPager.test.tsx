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
});
