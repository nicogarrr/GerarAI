import type { ReactNode } from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

let pathname = '/screener';
const refresh = vi.fn();
vi.mock('next/navigation', () => ({
    usePathname: () => pathname,
    useRouter: () => ({ refresh }),
    useSearchParams: () => new URLSearchParams(window.location.search),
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
import { LAST_GOOD_TTL_MS } from '@/lib/cache/last-good';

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
    window.history.replaceState(null, '', '/');
    refresh.mockClear();
    window.localStorage.clear();
});

describe('LastGoodScreen', () => {
    it('pantalla buena se guarda y al caer se sirve la copia fechada con reintento con estado', async () => {
        const { rerender } = render(tree(<main data-last-good-route="/screener"><h1>Screener</h1><p>{GOOD_TEXT}</p></main>));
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
        const { rerender } = render(tree(<main data-last-good-route="/screener"><p>{GOOD_TEXT}</p></main>));
        await new Promise((resolve) => setTimeout(resolve, 1600));
        rerender(tree(<main data-backend-offline><p>Motor de análisis desconectado</p></main>));
        await screen.findByTestId('last-good-snapshot');
        rerender(tree(<main data-last-good-route="/screener"><p>{GOOD_TEXT} Dato vivo otra vez.</p></main>));
        await waitFor(() => expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument());
        expect(screen.getByText(/Dato vivo otra vez/)).toBeVisible();
    });

    it('detecta una caída señalada únicamente por el atributo del motor', async () => {
        const { container } = render(tree(<main data-last-good-route="/screener"><p>{GOOD_TEXT}</p></main>));
        await new Promise((resolve) => setTimeout(resolve, 1600));

        container.querySelector('main')!.setAttribute('data-backend-offline', '');

        expect(await screen.findByTestId('last-good-snapshot')).toHaveTextContent(GOOD_TEXT.trim());
    });

    it('retira la copia cuando el motor recupera sin volver a montar contenido', async () => {
        const { container, rerender } = render(tree(<main data-last-good-route="/screener"><p>{GOOD_TEXT}</p></main>));
        await new Promise((resolve) => setTimeout(resolve, 1600));
        rerender(tree(<main data-backend-offline><p>{GOOD_TEXT} Dato vivo de nuevo.</p></main>));
        await screen.findByTestId('last-good-snapshot');

        container.querySelector('div[aria-hidden] main')!.removeAttribute('data-backend-offline');

        await waitFor(() => expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument());
        expect(screen.getByText(/Dato vivo de nuevo/)).toBeVisible();
    });

    it('deja de mostrar la copia del filtro anterior al cambiar solo la query', async () => {
        window.history.replaceState(null, '', '/screener?sector=energia');
        const { rerender } = render(tree(<main data-last-good-route="/screener?sector=energia"><p>{GOOD_TEXT}</p></main>));
        await new Promise((resolve) => setTimeout(resolve, 1600));
        const offline = <main data-backend-offline><p>Motor no disponible</p></main>;
        rerender(tree(offline));
        await screen.findByTestId('last-good-snapshot');

        window.history.replaceState(null, '', '/screener?sector=salud');
        rerender(tree(offline));
        expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();
        expect(screen.getByText('Motor no disponible')).toBeVisible();

        window.history.replaceState(null, '', '/screener?sector=energia');
        rerender(tree(offline));
        expect(await screen.findByTestId('last-good-snapshot')).toHaveTextContent(GOOD_TEXT.trim());
    });

    it('solo guarda filas acreditadas para el filtro, incluso si la navegación tarda más que la captura', async () => {
        vi.useFakeTimers();
        try {
            const routeA = '/screener?sector=energia';
            const routeB = '/screener?sector=salud';
            const rowsA = <main data-last-good-route={routeA}><p>{GOOD_TEXT} Energía solamente.</p></main>;
            const rowsB = <main data-last-good-route={routeB}><p>{GOOD_TEXT} Salud solamente.</p></main>;
            const offline = <main data-backend-offline><p>Motor no disponible</p></main>;
            const advance = async () => {
                await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
            };

            window.history.replaceState(null, '', routeA);
            const { rerender } = render(tree(rowsA));
            await advance();
            window.history.replaceState(null, '', routeB);
            rerender(tree(rowsA)); // La URL entra antes que el árbol de datos.
            await advance(); // Supera tanto el plazo de evaluación como el de captura.
            rerender(tree(offline));
            await advance();
            expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();
            expect(screen.getByText('Motor no disponible')).toBeVisible();

            rerender(tree(rowsB));
            await advance();
            rerender(tree(offline));
            await advance();
            expect(screen.getByTestId('last-good-snapshot')).toHaveTextContent('Salud solamente.');
            expect(screen.getByTestId('last-good-snapshot')).not.toHaveTextContent('Energía solamente.');

            window.history.replaceState(null, '', routeA);
            rerender(tree(offline));
            await advance();
            expect(screen.getByTestId('last-good-snapshot')).toHaveTextContent('Energía solamente.');
            expect(screen.getByTestId('last-good-snapshot')).not.toHaveTextContent('Salud solamente.');
        } finally {
            vi.useRealTimers();
        }
    });

    it('al quitar la query de Screener guarda solo los datos nuevos de la vista sin filtro', async () => {
        vi.useFakeTimers();
        try {
            const filtered = '/screener?sector=energia';
            const filteredRows = <main data-last-good-route={filtered}><p>{GOOD_TEXT} Energía solamente.</p></main>;
            const defaultRows = <main data-last-good-route="/screener"><p>{GOOD_TEXT} Vista por defecto.</p></main>;
            const offline = <main data-backend-offline><p>Motor no disponible</p></main>;
            const advance = async () => {
                await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
            };
            window.history.replaceState(null, '', filtered);
            const { rerender } = render(tree(filteredRows));
            await advance();
            window.history.replaceState(null, '', '/screener');
            rerender(tree(filteredRows));
            await advance();
            rerender(tree(offline));
            await advance();
            expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();

            rerender(tree(defaultRows));
            await advance();
            rerender(tree(offline));
            await advance();
            expect(screen.getByTestId('last-good-snapshot')).toHaveTextContent('Vista por defecto.');
            expect(screen.getByTestId('last-good-snapshot')).not.toHaveTextContent('Energía solamente.');
        } finally {
            vi.useRealTimers();
        }
    });

    it('no clona el árbol DOM completo (cloneNode) al evaluar o capturar una pantalla buena', async () => {
        vi.useFakeTimers();
        const cloneSpy = vi.spyOn(Node.prototype, 'cloneNode');
        try {
            render(tree(<main data-last-good-route="/screener"><p>{GOOD_TEXT}</p></main>));
            await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
            expect(cloneSpy).not.toHaveBeenCalled();
        } finally {
            cloneSpy.mockRestore();
            vi.useRealTimers();
        }
    });

    it('deja una entrada directa a DCA fuera de la envoltura, como antes', () => {
        pathname = '/propicks';
        window.history.replaceState(null, '', '/propicks?tab=dca');
        const { container } = render(tree(<main><p>Filas DCA</p></main>));
        expect(container.querySelector('[data-last-good-screen]')).toBeNull();
    });

    it('retira una copia visible al vencer, aunque no cambie el DOM del motor', async () => {
        vi.useFakeTimers();
        try {
            const rows = <main data-last-good-route="/screener"><p>{GOOD_TEXT}</p></main>;
            const offline = <main data-backend-offline><p>Motor no disponible</p></main>;
            const advance = async (ms: number) => {
                await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
            };
            const { rerender } = render(tree(rows));
            await advance(1_600);
            rerender(tree(offline));
            await advance(400);
            const snapshot = screen.getByTestId('last-good-snapshot');
            const timestamp = /fecha\(([^)]+)\)/.exec(snapshot.textContent ?? '')?.[1];
            expect(timestamp).toBeDefined();
            await advance(Date.parse(timestamp!) + LAST_GOOD_TTL_MS - Date.now() - 1);
            expect(snapshot).toBeVisible();
            await advance(1);
            expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();
            expect(screen.getByText('Motor no disponible')).toBeVisible();
        } finally {
            vi.useRealTimers();
        }
    });

    it('al reanudar la pestaña comprueba el reloj aunque no haya corrido el temporizador', async () => {
        vi.useFakeTimers();
        try {
            const { rerender } = render(tree(<main><p>{GOOD_TEXT}</p></main>));
            await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
            rerender(tree(<main data-backend-offline><p>Motor no disponible</p></main>));
            await act(async () => { await vi.advanceTimersByTimeAsync(400); });
            expect(screen.getByTestId('last-good-snapshot')).toBeVisible();
            vi.setSystemTime(Date.now() + LAST_GOOD_TTL_MS);
            fireEvent(window, new Event('pageshow'));
            expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });

    it('vuelve a guardar las mismas filas si regresan en vivo después de caducar', async () => {
        vi.useFakeTimers();
        try {
            const rows = <main data-last-good-route="/screener"><p>{GOOD_TEXT}</p></main>;
            const offline = <main data-backend-offline><p>Motor no disponible</p></main>;
            const advance = async (ms: number) => {
                await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
            };
            const { rerender } = render(tree(rows));
            await advance(1_600);
            rerender(tree(offline));
            await advance(400);
            const original = screen.getByTestId('last-good-snapshot').textContent;
            await advance(LAST_GOOD_TTL_MS);
            rerender(tree(rows));
            await advance(1_600);
            expect(screen.getByText(GOOD_TEXT.trim())).toBeVisible();
            rerender(tree(offline));
            await advance(400);
            expect(screen.getByTestId('last-good-snapshot')).not.toHaveTextContent(original!);
            expect(screen.getByTestId('last-good-snapshot')).toHaveTextContent(GOOD_TEXT.trim());
        } finally {
            vi.useRealTimers();
        }
    });

    it('conserva las filas válidas durante una carga larga de página completa, aunque el esqueleto tenga mucho texto', async () => {
        vi.useFakeTimers();
        try {
            pathname = '/recomendaciones';
            const longText = GOOD_TEXT.repeat(12);
            const advance = async () => {
                await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
            };
            const { rerender } = render(tree(<main><p>{longText} Filas confirmadas.</p></main>));
            await advance();
            rerender(tree(<main aria-busy="true"><p>{longText} Esqueleto de la página.</p></main>));
            await advance();
            rerender(tree(<main data-backend-offline><p>Motor no disponible</p></main>));
            await advance();
            const snapshot = screen.getByTestId('last-good-snapshot');
            expect(snapshot).toHaveTextContent('Filas confirmadas.');
            expect(snapshot).not.toHaveTextContent('Esqueleto de la página.');
        } finally {
            vi.useRealTimers();
        }
    });

    it('una tarjeta ocupada no toma toda la página por carga ni oculta sus filas vivas', async () => {
        vi.useFakeTimers();
        try {
            pathname = '/recomendaciones';
            const { rerender } = render(tree(<main><p>{GOOD_TEXT.repeat(12)}</p></main>));
            await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
            rerender(tree(<main><p>{GOOD_TEXT.repeat(12)} Filas vivas.</p><section aria-busy="true">Cargando tarjeta</section></main>));
            await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
            expect(screen.getByText(/Filas vivas/)).toBeVisible();
            expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });

    it('da su propio plazo a una recarga tardía y solo entonces muestra la copia', async () => {
        vi.useFakeTimers();
        try {
            pathname = '/recomendaciones';
            const rows = <main><p>{GOOD_TEXT} Filas confirmadas.</p></main>;
            const refreshRows = <main aria-busy="true"><p>{GOOD_TEXT} Cargando de nuevo.</p></main>;
            const advance = async (ms: number) => {
                await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
            };
            const { rerender } = render(tree(rows));
            await advance(1_600);
            rerender(tree(refreshRows));
            await advance(330);
            rerender(tree(rows)); // Una carga breve no deja un vencimiento pendiente.
            await advance(500);
            expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();

            rerender(tree(refreshRows));
            await advance(330); // 300 ms de observación + parte del plazo simulado de 60 ms.
            expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();
            expect(screen.getByText(/Cargando de nuevo/)).toBeVisible();
            await advance(100);
            expect(screen.getByTestId('last-good-snapshot')).toHaveTextContent('Filas confirmadas.');
            rerender(tree(rows));
            await advance(500);
            expect(screen.queryByTestId('last-good-snapshot')).not.toBeInTheDocument();
            expect(screen.getByText(/Filas confirmadas/)).toBeVisible();
        } finally {
            vi.useRealTimers();
        }
    });

    it('ruta excluida se pinta tal cual, sin envoltorio ni captura', () => {
        pathname = '/portfolio';
        const { container } = render(tree(<main data-last-good-route="/screener"><p>{GOOD_TEXT}</p></main>));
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
