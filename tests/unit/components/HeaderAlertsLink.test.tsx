import { useLayoutEffect } from 'react';
import { renderToString } from 'react-dom/server';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import HeaderAlertsLink from '@/components/layout/HeaderAlertsLink';
import { publishInboxCount } from '@/lib/alerts/inbox';

const route = vi.hoisted(() => ({ path: '/watchlist' }));
vi.mock('next/navigation', () => ({ usePathname: () => route.path }));

const count = { open: 1301, critical: 1, high: 1000, medium: 300, low: 0, info: 0 };
const response = () => Response.json({ data: count });

afterEach(() => {
    route.path = '/watchlist';
    window.sessionStorage.clear();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
});

it('solo abrevia la insignia; mientras recalcula y tras un fallo mantiene el último valor bueno y al reconectar lo refresca', async () => {
    const read = vi.fn().mockResolvedValueOnce(response()).mockRejectedValueOnce(new Error('offline'))
        .mockResolvedValueOnce(response());
    vi.stubGlobal('fetch', read);
    render(<HeaderAlertsLink label="Alertas" />);
    // La campana numera crítica+alta, lo mismo que «por revisar» en la
    // bandeja: 1 + 1.000 se abrevia a 999+, no se queda en la crítica.
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    const bell = screen.getByRole('link', { name: 'Alertas: 1.001 eventos por revisar (crítica o alta) de 1.301 eventos abiertos en la bandeja. No son reglas activas.' });
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    await act(async () => {});
    // El recálculo falló (offline): el contador no desaparece.
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    expect(bell).toHaveAccessibleName('Alertas: 1.001 eventos por revisar (crítica o alta) de 1.301 eventos abiertos en la bandeja. No son reglas activas.');
    fireEvent(window, new Event('online'));
    expect(await screen.findByTestId('alerts-badge')).toBeVisible();
    expect(read).toHaveBeenCalledTimes(3);
});

it.each([
    // Un solo evento: antes «1 eventos por revisar de 1 eventos abiertos».
    [{ open: 1, critical: 1, high: 0, medium: 0, low: 0, info: 0 },
        'Alertas: 1 evento por revisar (crítica o alta) de 1 evento abierto en la bandeja. No son reglas activas.'],
    [{ open: 302, critical: 0, high: 1, medium: 301, low: 0, info: 0 },
        'Alertas: 1 evento por revisar (crítica o alta) de 302 eventos abiertos en la bandeja. No son reglas activas.'],
    [{ open: 1, critical: 0, high: 0, medium: 1, low: 0, info: 0 },
        'Alertas: 0 eventos por revisar (crítica o alta) de 1 evento abierto en la bandeja. No son reglas activas.'],
])('el nombre accesible concuerda en singular y plural (%o)', async (single, expected) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(Response.json({ data: single })));
    render(<HeaderAlertsLink label="Alertas" />);
    await waitFor(() => expect(screen.getByRole('link')).toHaveAccessibleName(expected));
});

it('sin sesión (401) sí retira el conteo privado', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(response())
        .mockResolvedValueOnce(new Response(null, { status: 401 })));
    render(<HeaderAlertsLink label="Alertas" />);
    await screen.findByTestId('alerts-badge');
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(screen.queryByTestId('alerts-badge')).toBeNull());
    expect(screen.getByRole('link')).toHaveAccessibleName('Alertas');
});

it.each([
    () => new Response(null, { status: 503 }),
    () => Response.json({ data: count, error: 'unavailable' }),
    () => Response.json({ data: { ...count, open: 3 } }),
])('un recálculo fallido o inválido no borra el último valor bueno', async (failure) => {
    const read = vi.fn().mockResolvedValueOnce(response()).mockResolvedValueOnce(failure());
    vi.stubGlobal('fetch', read);
    render(<HeaderAlertsLink label="Alertas" />);
    await screen.findByTestId('alerts-badge');
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    await act(async () => {});
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
});

it('mientras el refresco recalcula el badge sigue visible', async () => {
    let finish!: (value: Response) => void;
    const pending = new Promise<Response>((resolve) => { finish = resolve; });
    const read = vi.fn().mockResolvedValueOnce(response()).mockReturnValueOnce(pending);
    vi.stubGlobal('fetch', read);
    render(<HeaderAlertsLink label="Alertas" />);
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    await act(async () => { finish(Response.json({ data: { ...count, open: 302, high: 1 } })); });
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
});

it('la lectura lenta de Inicio no pisa la bandeja al navegar', async () => {
    let finish!: (value: Response) => void;
    const slow = new Promise<Response>((resolve) => { finish = resolve; });
    const read = vi.fn((_url: string, _init?: RequestInit) => slow);
    vi.stubGlobal('fetch', read);
    const { rerender } = render(<HeaderAlertsLink label="Alertas" />);
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
    route.path = '/alerts';
    rerender(<HeaderAlertsLink label="Alertas" />);
    expect(read.mock.calls[0]?.[1]?.signal?.aborted).toBe(true);
    // En /alerts la campana lee el badge hasta que la bandeja publica;
    // esa segunda lectura también se cancela al publicar.
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    act(() => publishInboxCount({ ...count, open: 302, high: 1 }));
    expect(read.mock.calls[1]?.[1]?.signal?.aborted).toBe(true);
    await act(async () => { finish(response()); await slow; });
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    expect(screen.getByRole('link')).toHaveAccessibleName('Alertas: 2 eventos por revisar (crítica o alta) de 302 eventos abiertos en la bandeja. No son reglas activas.');
    expect(read).toHaveBeenCalledTimes(2);
});


it('cancela la lectura pendiente al desmontar la campana', async () => {
    let signal: AbortSignal | null | undefined;
    const read = vi.fn((_url: string, init?: RequestInit) => {
        signal = init?.signal;
        const requestSignal = signal;
        return new Promise<Response>((_resolve, reject) => {
            requestSignal?.addEventListener('abort', () => reject(requestSignal.reason), { once: true });
        });
    });
    vi.stubGlobal('fetch', read);
    const { unmount } = render(<HeaderAlertsLink label="Alertas" />);
    await waitFor(() => expect(signal?.aborted).toBe(false));
    unmount();
    expect(signal?.aborted).toBe(true);
});

it('al entrar en /alerts mantiene el último valor bueno mientras la bandeja calcula y luego publica el suyo', async () => {
    const read = vi.fn().mockResolvedValue(response());
    vi.stubGlobal('fetch', read);
    const { rerender } = render(<HeaderAlertsLink label="Alertas" />);
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    route.path = '/alerts';
    rerender(<HeaderAlertsLink label="Alertas" />);
    // Mientras la bandeja calcula su total exacto el contador de Inicio
    // se queda: no desaparece al navegar ni durante el «calculando».
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    act(() => publishInboxCount({ open: 2216, critical: 8, high: 59, medium: 900, low: 1200, info: 49 }));
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^67$/);
});

it('aterrizar en /alerts sin copia no deja la campana sin contador si la bandeja no publica', async () => {
    route.path = '/alerts';
    const read = vi.fn().mockResolvedValueOnce(response())
        .mockResolvedValueOnce(Response.json({ data: { ...count, open: 302, high: 1 } }));
    vi.stubGlobal('fetch', read);
    let now = Date.now();
    vi.spyOn(Date, 'now').mockImplementation(() => now);
    render(<HeaderAlertsLink label="Alertas" userId="u-direct" />);
    // La bandeja nunca publica (carga lenta o fallida): el contador
    // viene del mismo open-count, no queda en blanco.
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    // Al volver a la pestaña sin publicación, el total se refresca y
    // converge con el de la bandeja en vez de quedarse congelado.
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    // En cuanto la bandeja publica, manda ella: el foco ya no lee el badge.
    act(() => publishInboxCount(accountCount(5)));
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^5$/);
    now += 2_000;
    fireEvent(window, new Event('focus'));
    await act(async () => {});
    expect(read).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^5$/);
});

it('al recargar repinta el último valor bueno del usuario mientras llega la lectura fresca', async () => {
    const read = vi.fn().mockResolvedValueOnce(response())
        .mockReturnValueOnce(new Promise<Response>(() => {}));
    vi.stubGlobal('fetch', read);
    const first = render(<HeaderAlertsLink label="Alertas" userId="u1" />);
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    first.unmount();
    // Recarga con la lectura fresca aún en vuelo: el contador no
    // desaparece en el primer pintado.
    render(<HeaderAlertsLink label="Alertas" userId="u1" />);
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
});

it('el último valor bueno de otra cuenta no se repinta en un navegador compartido', async () => {
    window.sessionStorage.setItem(
        'gerarai:alerts-badge:u1',
        JSON.stringify({ count, at: Date.now() }),
    );
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise<Response>(() => {})));
    render(<HeaderAlertsLink label="Alertas" userId="u2" />);
    await act(async () => {});
    expect(screen.queryByTestId('alerts-badge')).toBeNull();
});

const accountCount = (n: number) => ({ open: n, critical: 0, high: n, medium: 0, low: 0, info: 0 });
const accountCache = (userId: string, n: number) => window.sessionStorage.setItem(
    `gerarai:alerts-badge:${userId}`,
    JSON.stringify({ count: accountCount(n), at: Date.now() }),
);

it('en el mismo header, una identidad nueva no pinta ni anuncia el conteo anterior antes de sus efectos', async () => {
    accountCache('a', 31);
    accountCache('b', 2);
    let finishOld!: (value: Response) => void;
    let finishNew!: (value: Response) => void;
    const read = vi.fn((_url: string, _init?: RequestInit) => new Promise<Response>(() => {}))
        .mockReturnValueOnce(new Promise<Response>((resolve) => { finishOld = resolve; }))
        .mockReturnValueOnce(new Promise<Response>((resolve) => { finishNew = resolve; }));
    vi.stubGlobal('fetch', read);
    const committed: Array<{ badge: string | null; label: string | null }> = [];
    function SameHeader({ userId }: { userId: string }) {
        useLayoutEffect(() => {
            if (userId === 'b') committed.push({
                badge: document.querySelector('[data-testid="alerts-badge"]')?.textContent ?? null,
                label: document.querySelector('a[href="/alerts"]')?.getAttribute('aria-label') ?? null,
            });
        }, [userId]);
        return <HeaderAlertsLink label="Alertas" userId={userId} />;
    }
    const { rerender } = render(<SameHeader userId="a" />);
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^31$/);
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
    rerender(<SameHeader userId="b" />);
    expect(committed[0]).toEqual({
        badge: '2',
        label: 'Alertas: 2 eventos por revisar (crítica o alta) de 2 eventos abiertos en la bandeja. No son reglas activas.',
    });
    expect(committed.every(({ badge, label }) => badge !== '31' && !label?.includes('31'))).toBe(true);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    expect(screen.getByRole('link')).toHaveAccessibleName(/^Alertas: 2 eventos por revisar/);
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    expect(read.mock.calls[0]?.[1]?.signal?.aborted).toBe(true);
    await act(async () => { finishOld(Response.json({ data: accountCount(81) })); });
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    expect(JSON.parse(window.sessionStorage.getItem('gerarai:alerts-badge:b')!).count.open).toBe(2);
    await act(async () => { finishNew(Response.json({ data: accountCount(5) })); });
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^5$/);
});

it('en la bandeja, cambiar a una cuenta sin copia oculta el conteo anterior y lee el suyo', async () => {
    route.path = '/alerts';
    accountCache('a', 31);
    const read = vi.fn().mockReturnValue(new Promise<Response>(() => {}));
    vi.stubGlobal('fetch', read);
    const { rerender } = render(<HeaderAlertsLink label="Alertas" userId="a" />);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^31$/);
    // La primera lectura va en microtask: sin esperarla, el cambio de
    // cuenta la cancela antes de salir y el total de lecturas varía.
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
    rerender(<HeaderAlertsLink label="Alertas" userId="b" />);
    expect(screen.queryByTestId('alerts-badge')).toBeNull();
    expect(screen.getByRole('link')).toHaveAccessibleName('Alertas');
    // Sin copia de b, la campana pide su badge en vez de esperar a que
    // la bandeja publique; el conteo de a nunca se repinta.
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId('alerts-badge')).toBeNull();
    act(() => publishInboxCount(accountCount(2)));
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    expect(JSON.parse(window.sessionStorage.getItem('gerarai:alerts-badge:b')!).count.open).toBe(2);
    expect(JSON.parse(window.sessionStorage.getItem('gerarai:alerts-badge:a')!).count.open).toBe(31);
});

it('un primer fetch fallido reintenta en corto y el badge aparece sin esperar al minuto', async () => {
    vi.useFakeTimers();
    const read = vi.fn().mockRejectedValueOnce(new Error('offline'))
        .mockResolvedValueOnce(response());
    vi.stubGlobal('fetch', read);
    render(<HeaderAlertsLink label="Alertas" userId="u1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(read).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('alerts-badge')).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
    expect(read).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
});

it('con límite de peticiones no reintenta antes de su ventana', async () => {
    vi.useFakeTimers();
    const read = vi.fn().mockResolvedValue(
        Response.json({ data: null, error: 'ui.sectionError.rateLimit' }),
    );
    vi.stubGlobal('fetch', read);
    render(<HeaderAlertsLink label="Alertas" userId="u1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(8_000); });
    expect(read).toHaveBeenCalledTimes(1);
});


it('mantiene la copia admitida al pasar el TTL durante un rerender y el gestor puede retirarla', async () => {
    route.path = '/alerts';
    const read = vi.fn().mockReturnValue(new Promise<Response>(() => {}));
    vi.stubGlobal('fetch', read);
    const now = Date.now();
    const clock = vi.spyOn(Date, 'now').mockReturnValue(now - 30 * 60_000 + 1_000);
    accountCache('ttl-open', 2);
    clock.mockReturnValue(now);
    const { rerender } = render(<HeaderAlertsLink label="Alertas" userId="ttl-open" />);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    clock.mockReturnValue(now + 1_001);
    rerender(<HeaderAlertsLink label="Alertas" userId="ttl-open" />);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    expect(screen.getByRole('link')).toHaveAccessibleName(/^Alertas: 2 eventos por revisar/);
    // La copia se pinta mientras la lectura del badge sigue en vuelo.
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
    act(() => publishInboxCount(null));
    expect(screen.queryByTestId('alerts-badge')).not.toBeInTheDocument();
    expect(window.sessionStorage.getItem('gerarai:alerts-badge:ttl-open')).toBeNull();
    act(() => publishInboxCount(accountCount(5)));
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^5$/);
});

it('el reloj sigue impidiendo admitir una copia caducada en un montaje nuevo de la misma cuenta', () => {
    route.path = '/alerts';
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise<Response>(() => {})));
    const now = Date.now();
    const clock = vi.spyOn(Date, 'now').mockReturnValue(now - 30 * 60_000 + 1_000);
    accountCache('ttl-remount', 2);
    clock.mockReturnValue(now);
    const { unmount } = render(<HeaderAlertsLink label="Alertas" userId="ttl-remount" />);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    unmount();
    clock.mockReturnValue(now + 1_001);
    render(<HeaderAlertsLink label="Alertas" userId="ttl-remount" />);
    expect(screen.queryByTestId('alerts-badge')).not.toBeInTheDocument();
    expect(screen.getByRole('link')).toHaveAccessibleName('Alertas');
});

it('un HTTP 401 retira la copia de la misma cuenta incluso antes de la primera lectura viva', async () => {
    accountCache('ttl-401', 9);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 401 })));
    render(<HeaderAlertsLink label="Alertas" userId="ttl-401" />);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^9$/);
    await waitFor(() => expect(screen.queryByTestId('alerts-badge')).not.toBeInTheDocument());
    expect(window.sessionStorage.getItem('gerarai:alerts-badge:ttl-401')).toBeNull();
    expect(screen.getByRole('link')).toHaveAccessibleName('Alertas');
});


it('el HTML de servidor nunca usa la copia del navegador', () => {
    route.path = '/alerts';
    accountCache('ttl-ssr', 2);
    const html = renderToString(<HeaderAlertsLink label="Alertas" userId="ttl-ssr" />);
    expect(html).toContain('aria-label="Alertas"');
    expect(html).not.toContain('data-testid="alerts-badge"');
});

it('en /inicio reutiliza ALERT_INBOX_COUNT sin pedir /api/alerts/badge al montar', async () => {
    vi.useFakeTimers();
    route.path = '/inicio';
    const read = vi.fn().mockResolvedValue(response());
    vi.stubGlobal('fetch', read);
    render(<HeaderAlertsLink label="Alertas" userId="u-home" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(1_000); });
    expect(read).not.toHaveBeenCalled();
    act(() => publishInboxCount(accountCount(4)));
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^4$/);
    await act(async () => { await vi.advanceTimersByTimeAsync(5_000); });
    expect(read).not.toHaveBeenCalled();
});

it('en /inicio lanza /api/alerts/badge como respaldo a los 3500 ms si no llega ALERT_INBOX_COUNT', async () => {
    vi.useFakeTimers();
    route.path = '/inicio';
    const read = vi.fn().mockResolvedValue(response());
    vi.stubGlobal('fetch', read);
    render(<HeaderAlertsLink label="Alertas" userId="u-home-fallback" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(3_499); });
    expect(read).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(read).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
});
