import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ copySharedList: vi.fn() }));
vi.mock('@/lib/actions/shared-lists.actions', () => api);

import { SharedListCopyButton } from '@/components/research/SharedListCopyButton';
import { LocaleProvider } from '@/lib/i18n/client';

beforeEach(() => vi.resetAllMocks());

describe('SharedListCopyButton', () => {
    it('rehabilita el botón tras un rechazo y permite completar el reintento', async () => {
        api.copySharedList.mockRejectedValueOnce(new Error('detalle interno')).mockResolvedValueOnce({ ok: true, data: { added: 1, already: 2 } });
        render(<SharedListCopyButton token="fixture" />);
        const button = screen.getByRole('button', { name: 'Copiar a mi watchlist' });
        fireEvent.click(button);
        expect(button).toBeDisabled();
        expect(await screen.findByText('Las listas no están disponibles ahora.')).toBeVisible();
        expect(button).toBeEnabled();
        expect(screen.queryByText('detalle interno')).not.toBeInTheDocument();
        fireEvent.click(button);
        expect(await screen.findByText('Añadidos 1 símbolos (2 ya los seguías).')).toBeVisible();
        expect(api.copySharedList).toHaveBeenCalledTimes(2);
    });

    it.each([['es', 'Inicia sesión para copiar esta lista.'], ['en', 'Sign in to copy this list.']] as const)(
        'un 401 orienta a iniciar sesión en %s', async (locale, notice) => {
            api.copySharedList.mockResolvedValueOnce({ ok: false, status: 401 });
            render(<LocaleProvider locale={locale}><SharedListCopyButton token="fixture" /></LocaleProvider>);
            fireEvent.click(screen.getByRole('button'));
            expect(await screen.findByText(notice)).toBeVisible();
            expect(screen.getByRole('button')).toBeEnabled();
        },
    );
});
