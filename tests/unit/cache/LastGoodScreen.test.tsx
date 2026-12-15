import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

let pathname = '/screener';
const refresh = vi.fn();
vi.mock('next/navigation', () => ({
    usePathname: () => pathname,
    useRouter: () => ({ refresh }),
}));
vi.mock('@/lib/i18n/client', () => ({
    useT: () => (key: string, params?: Record<string, unknown>) =>
        params ? `${key}:${Object.values(params).join(',')}` : key,
    useFormat: () => ({ formatUserDateTime: (iso: string) => `fecha(${iso})` }),
}));
// Plazo corto de verdad en el test: 60 ms en vez de 8 s.
vi.mock('@/lib/cache/last-good', async (importOriginal) => {
    const original = await importOriginal<typeof import('@/lib/cache/last-good')>();
    return { ...original, LAST_GOOD_TIMEOUT_MS: 60 };
});

import { PrivateViewCacheScope } from '@/components/PrivateViewCacheScope';
import { LastGoodScreen } from '@/components/cache/LastGoodScreen';

const GOOD_TEXT =
    'Screener con empresas, precios, valoración y filtros aplicados en pantalla. '.repeat(4);

function tree(children: ReactNode) {
    return (
        <PrivateViewCacheScope userId="fixture-A">
            <LastGoodScreen>{children}</LastGoodScreen>
        </PrivateViewCacheScope>
    );
}

beforeEach(() => {
    pathname = '/screener';
    refresh.mockClear();
    window.localStorage.clear();
});

describe('LastGoodScreen', () => {
    it('pantalla buena se guarda y al caer se sirve la copia fechada con reintento con estado', async () => {
        const { rerender } = render(tree(<main><h1>Screener</h1><p>{GOOD_TEXT}</p></main>));
        expect(screen.getByText(GOOD_TEXT.trim())).toBeVisible();
        // Captura tras asentar el streaming (evaluación + respiro).
        await new Promise((resolve) => setTimeout(resolve, 1600));
        expect(window.localStorage.length).toBe(0);

        rerender(
            tree(
                <main data-backend-offline>
                    <h1>Screener no está disponible ahora mismo</h1>
                    <p>Esta pantalla necesita el servidor de GerarAI.</p>
                </main>,
            ),
        );
        const snapshot = await screen.findByTestId('last-good-snapshot');
        expect(snapshot).toHaveTextContent('ui.system.staleData:fecha(');
        expect(snapshot).toHaveTextContent(GOOD_TEXT.trim().slice(0, 40));

        const retry = screen.getByRole('button', { name: /common\.actions\.retry/ });
        fireEvent.click(retry);
        expect(refresh).toHaveBeenCalledTimes(1);
        expect(retry).toBeDisabled();
        expect(screen.getByText('ui.system.autoRetryWaiting')).toBeVisible();
        // Vencido el plazo sin dato bueno: estado final accionable.
        await waitFor(() => expect(screen.getByText('ui.system.autoRetryDone')).toBeVisible());
        expect(screen.getByRole('button', { name: /common\.actions\.retry/ })).toBeEnabled();
    });

    it('al volver el dato bueno la copia se retira sola', async () => {
        const { rerender } = render(tree(<main><p>{GOOD_TEXT}</p></main>));
        await new Promise((resolve) => setTimeout(resolve, 1600));
        rerender(tree(<main data-backend-offline><p>Motor de análisis desconectado</p></main>));
        await screen.findByTestId('last-good-snapshot');
        rerender(tree(<main><p>{GOOD_TEXT} Dato vivo otra vez.</p></main>));
        await waitFor(() => expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument());
        expect(screen.getByText(/Dato vivo otra vez/)).toBeVisible();
    });

    it('detecta una caída señalada únicamente por el atributo del motor', async () => {
        const { container } = render(tree(<main><p>{GOOD_TEXT}</p></main>));
        await new Promise((resolve) => setTimeout(resolve, 1600));

        container.querySelector('main')!.setAttribute('data-backend-offline', '');

        expect(await screen.findByTestId('last-good-snapshot')).toHaveTextContent(GOOD_TEXT.trim());
    });

    it('retira la copia cuando el motor recupera sin volver a montar contenido', async () => {
        const { container, rerender } = render(tree(<main><p>{GOOD_TEXT}</p></main>));
        await new Promise((resolve) => setTimeout(resolve, 1600));
        rerender(tree(<main data-backend-offline><p>{GOOD_TEXT} Dato vivo de nuevo.</p></main>));
        await screen.findByTestId('last-good-snapshot');

        container.querySelector('div[aria-hidden] main')!.removeAttribute('data-backend-offline');

        await waitFor(() => expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument());
        expect(screen.getByText(/Dato vivo de nuevo/)).toBeVisible();
    });

    it('ruta excluida se pinta tal cual, sin envoltorio ni captura', () => {
        pathname = '/portfolio';
        const { container } = render(tree(<main><p>{GOOD_TEXT}</p></main>));
        expect(container.querySelector('[data-last-good-screen]')).toBeNull();
        expect(screen.getByText(GOOD_TEXT.trim())).toBeVisible();
    });

    it('carga vencida sin copia muestra aviso accionable con reintento', async () => {
        render(tree(<main aria-busy="true"><p>Cargando…</p></main>));
        const bar = await screen.findByTestId('last-good-timeout');
        expect(bar).toHaveTextContent('ui.system.timedOutTitle');
        fireEvent.click(screen.getByRole('button', { name: /common\.actions\.retry/ }));
        expect(refresh).toHaveBeenCalledTimes(1);
    });
});
