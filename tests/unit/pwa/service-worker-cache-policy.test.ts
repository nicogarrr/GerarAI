import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';

/**
 * Política de caché del service worker (PWA fase 1). El SW es delicado —una
 * caché equivocada rompe deploys o fuga datos de usuario— así que se ejecuta
 * de verdad con un entorno simulado: self, caches y fetch son mocks y se
 * disparan los listeners reales de public/sw.js.
 *
 * Reglas fijadas (del encargo): cache-first SOLO para estáticos versionados
 * (/_next/static/, /assets/); /api NUNCA se sirve desde caché ni se guarda;
 * ninguna respuesta con Set-Cookie se cachea; las navegaciones van a red y
 * solo caen a la página sintética «sin conexión» si la red falla; skipWaiting
 * es controlado (mensaje de la página), nunca automático; kill-switch con
 * bump de versión.
 */
const SRC = readFileSync('public/sw.js', 'utf8');
// Versión leída del propio SW: subir SW_VERSION no debe romcer esta suite.
const SW_VERSION = SRC.match(/const SW_VERSION = '([^']+)'/)?.[1] ?? 'DESCONOCIDA';
const CURRENT_CACHE = `cavaai-static-${SW_VERSION}`;
const ORIGIN = 'https://gerarai.duckdns.org';

type Handler = (event: never) => void;

function makeSw(options?: { kill?: boolean }) {
    let src = SRC;
    if (options?.kill) {
        expect(src).toContain('const KILL_SWITCH = false;');
        src = src.replace('const KILL_SWITCH = false;', 'const KILL_SWITCH = true;');
    }
    const handlers: Record<string, Handler> = {};
    const cacheStore = new Map<string, Response>();
    const cacheKeys = new Set<string>();
    const put = vi.fn((request: { url: string }, response: Response) => {
        cacheStore.set(request.url, response);
        return Promise.resolve();
    });
    const cachesMock = {
        match: vi.fn((request: { url: string }) => Promise.resolve(cacheStore.get(request.url))),
        open: vi.fn(() => Promise.resolve({ put })),
        keys: () => Promise.resolve([...cacheKeys]),
        delete: vi.fn((key: string) => {
            cacheKeys.delete(key);
            return Promise.resolve(true);
        }),
    };
    const selfMock = {
        location: { origin: ORIGIN },
        addEventListener: (type: string, handler: Handler) => {
            handlers[type] = handler;
        },
        skipWaiting: vi.fn(() => Promise.resolve()),
        clients: {
            claim: vi.fn(() => Promise.resolve()),
            matchAll: vi.fn((): Promise<unknown[]> => Promise.resolve([])),
            openWindow: vi.fn(() => Promise.resolve({})),
        },
        registration: { unregister: vi.fn(() => Promise.resolve(true)), showNotification: vi.fn(() => Promise.resolve()) },
    };
    const fetchMock = vi.fn();
    new Function('self', 'caches', 'fetch', src)(selfMock, cachesMock, fetchMock);
    return { handlers, cachesMock, cacheStore, cacheKeys, put, selfMock, fetchMock };
}

function fireFetch(
    sw: ReturnType<typeof makeSw>,
    url: string,
    options?: { method?: string; mode?: string },
): { respondWith: ReturnType<typeof vi.fn>; response: () => Promise<Response> } {
    let promise: Promise<Response> | undefined;
    const respondWith = vi.fn((p: Promise<Response>) => {
        promise = p;
    });
    sw.handlers.fetch({
        request: { url, method: options?.method ?? 'GET', mode: options?.mode ?? 'cors' },
        respondWith,
    } as never);
    return {
        respondWith,
        response: () => {
            if (!promise) throw new Error('el SW no llamó a respondWith para esta petición');
            return promise;
        },
    };
}

function fireLifecycle(sw: ReturnType<typeof makeSw>, type: 'install' | 'activate'): Promise<unknown> {
    let promise: Promise<unknown> | undefined;
    sw.handlers[type]({ waitUntil: (p: Promise<unknown>) => {
        promise = p;
    } } as never);
    return promise ?? Promise.resolve();
}

describe('service worker: política de caché', () => {
    it('las rutas /api NUNCA se sirven desde caché ni se guardan: el SW ni las toca', async () => {
        const sw = makeSw();
        const { respondWith } = fireFetch(sw, `${ORIGIN}/api/portfolio`);
        expect(respondWith).not.toHaveBeenCalled();
        expect(sw.cachesMock.match).not.toHaveBeenCalled();
        expect(sw.fetchMock).not.toHaveBeenCalled();
        expect(sw.put).not.toHaveBeenCalled();
        // Ni siquiera una navegación directa a una ruta /api (barra de
        // direcciones): sin el corte por pathname caería al fallback offline.
        const nav = fireFetch(sw, `${ORIGIN}/api/health`, { mode: 'navigate' });
        expect(nav.respondWith).not.toHaveBeenCalled();
    });

    it('tampoco toca métodos que no son GET ni orígenes ajenos', () => {
        const sw = makeSw();
        expect(fireFetch(sw, `${ORIGIN}/_next/static/chunk.js`, { method: 'POST' }).respondWith).not.toHaveBeenCalled();
        expect(fireFetch(sw, 'https://cdn.example.com/lib.js').respondWith).not.toHaveBeenCalled();
    });

    it.each([
        ['estático versionado ajeno', 'https://cdn.example.com/_next/static/chunk.js', undefined],
        ['/assets ajeno', 'https://cdn.example.com/assets/icons/icon-192.png', undefined],
        ['navegación a otro origen', 'https://otro.example.com/research/GOOGL', 'navigate'],
        ['subdominio del mismo sitio', 'https://api.gerarai.duckdns.org/_next/static/chunk.js', undefined],
    ])('petición cross-origin (%s): el SW no la intercepta, ni red ni caché', (_name, url, mode) => {
        const sw = makeSw();
        const { respondWith } = fireFetch(sw, url, mode ? { mode } : undefined);
        expect(respondWith).not.toHaveBeenCalled();
        expect(sw.fetchMock).not.toHaveBeenCalled();
        expect(sw.cachesMock.match).not.toHaveBeenCalled();
        expect(sw.put).not.toHaveBeenCalled();
    });

    it('estáticos versionados: cache-hit no va a red', async () => {
        const sw = makeSw();
        const cached = new Response('desde caché');
        sw.cacheStore.set(`${ORIGIN}/_next/static/chunk-abc123.js`, cached);
        const { respondWith, response } = fireFetch(sw, `${ORIGIN}/_next/static/chunk-abc123.js`);
        expect(respondWith).toHaveBeenCalledOnce();
        await expect(response()).resolves.toBe(cached);
        expect(sw.fetchMock).not.toHaveBeenCalled();
    });

    it.each(['/_next/static/chunk.js', '/assets/icons/icon-192.png'])(
        'estático %s: cache-miss va a red y guarda la copia limpia',
        async (path) => {
            const sw = makeSw();
            sw.fetchMock.mockResolvedValue(new Response('fresco', { status: 200 }));
            const { response } = fireFetch(sw, `${ORIGIN}${path}`);
            const res = await response();
            expect(await res.text()).toBe('fresco');
            expect(sw.put).toHaveBeenCalledOnce();
        },
    );

    it('una respuesta con Set-Cookie jamás se cachea', async () => {
        const sw = makeSw();
        sw.fetchMock.mockResolvedValue(new Response('con cookie', { status: 200, headers: { 'set-cookie': 'sid=1' } }));
        const { response } = fireFetch(sw, `${ORIGIN}/_next/static/chunk.js`);
        await response();
        expect(sw.put).not.toHaveBeenCalled();
    });

    it('una respuesta de error tampoco se cachea', async () => {
        const sw = makeSw();
        sw.fetchMock.mockResolvedValue(new Response('boom', { status: 500 }));
        const { response } = fireFetch(sw, `${ORIGIN}/assets/icons/icon-512.png`);
        await response();
        expect(sw.put).not.toHaveBeenCalled();
    });

    it('las navegaciones van a red y NUNCA se cachean', async () => {
        const sw = makeSw();
        const page = new Response('<html>ficha</html>', { status: 200 });
        sw.fetchMock.mockResolvedValue(page);
        for (const path of ['/', '/research/GOOGL', '/portfolio']) {
            const { response } = fireFetch(sw, `${ORIGIN}${path}`, { mode: 'navigate' });
            await expect(response()).resolves.toBe(page);
        }
        expect(sw.put).not.toHaveBeenCalled();
    });

    it('navegación sin red: cae a la página sintética «Sin conexión», no a una caché', async () => {
        const sw = makeSw();
        sw.fetchMock.mockRejectedValue(new TypeError('fetch failed'));
        const { response } = fireFetch(sw, `${ORIGIN}/research/GOOGL`, { mode: 'navigate' });
        const res = await response();
        expect(res.headers.get('Content-Type')).toContain('text/html');
        expect(await res.text()).toContain('Sin conexión');
        expect(sw.cachesMock.match).not.toHaveBeenCalled();
    });

    it('navegación colgada (radio muerta/portal cautivo): a los 15 s cae al aviso, no espera minutos', async () => {
        vi.useFakeTimers();
        try {
            const sw = makeSw();
            // Fetch que solo termina cuando el SW aborta: la red ni responde ni falla.
            sw.fetchMock.mockImplementation((_request: unknown, init?: { signal?: AbortSignal }) =>
                new Promise((_resolve, reject) => {
                    init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
                }));
            const { response } = fireFetch(sw, `${ORIGIN}/research/GOOGL`, { mode: 'navigate' });
            const pending = response();
            await vi.advanceTimersByTimeAsync(14_999);
            let settled = false;
            void pending.then(() => { settled = true; });
            await Promise.resolve();
            expect(settled).toBe(false);
            await vi.advanceTimersByTimeAsync(1);
            const res = await pending;
            const html = await res.text();
            expect(html).toContain('Sin conexión');
            // Al volver la red, la página sintética se recarga sola.
            expect(html).toContain('addEventListener("online"');
        } finally {
            vi.useRealTimers();
        }
    });
});

describe('service worker: versionado, skipWaiting controlado y kill-switch', () => {
    it('la caché lleva la versión del SW y el kill-switch nace apagado', () => {
        expect(SW_VERSION).toMatch(/^\d{4}-\d{2}-\d{2}\.\d+$/);
        expect(SRC).toContain('const KILL_SWITCH = false;');
        expect(SRC).toContain('const CACHE = `cavaai-static-${SW_VERSION}`;');
    });

    it('una versión normal NO hace skipWaiting al instalarse (espera controlada)', async () => {
        const sw = makeSw();
        await fireLifecycle(sw, 'install');
        expect(sw.selfMock.skipWaiting).not.toHaveBeenCalled();
    });

    it('la página puede forzar la activación con un mensaje SKIP_WAITING', () => {
        const sw = makeSw();
        sw.handlers.message({ data: { type: 'SKIP_WAITING' } } as never);
        expect(sw.selfMock.skipWaiting).toHaveBeenCalledOnce();
    });

    it('mensajes ajenos no activan nada', () => {
        const sw = makeSw();
        sw.handlers.message({ data: { type: 'OTRO' } } as never);
        sw.handlers.message({ data: null } as never);
        expect(sw.selfMock.skipWaiting).not.toHaveBeenCalled();
    });

    it('activate limpia las cachés viejas y conserva la de la versión actual', async () => {
        const sw = makeSw();
        sw.cacheKeys.add('cavaai-shell-v1').add('cavaai-static-v3').add(CURRENT_CACHE);
        await fireLifecycle(sw, 'activate');
        expect(sw.cachesMock.delete).toHaveBeenCalledWith('cavaai-shell-v1');
        expect(sw.cachesMock.delete).toHaveBeenCalledWith('cavaai-static-v3');
        expect(sw.cachesMock.delete).not.toHaveBeenCalledWith(CURRENT_CACHE);
        expect(sw.selfMock.registration.unregister).not.toHaveBeenCalled();
        expect(sw.selfMock.clients.claim).toHaveBeenCalledOnce();
    });

    it('kill-switch: salta la espera, borra TODAS las cachés y se desregistra', async () => {
        const sw = makeSw({ kill: true });
        await fireLifecycle(sw, 'install');
        expect(sw.selfMock.skipWaiting).toHaveBeenCalledOnce();
        sw.cacheKeys.add(CURRENT_CACHE).add('cualquier-otra');
        await fireLifecycle(sw, 'activate');
        expect(sw.cachesMock.delete).toHaveBeenCalledWith(CURRENT_CACHE);
        expect(sw.cachesMock.delete).toHaveBeenCalledWith('cualquier-otra');
        expect(sw.selfMock.registration.unregister).toHaveBeenCalledOnce();
        expect(sw.selfMock.clients.claim).toHaveBeenCalledOnce();
    });

    it('con kill-switch el mensaje SKIP_WAITING no aplica (ya fuerza solo)', () => {
        const sw = makeSw({ kill: true });
        sw.handlers.message({ data: { type: 'SKIP_WAITING' } } as never);
        expect(sw.selfMock.skipWaiting).not.toHaveBeenCalled();
    });
});

function firePush(sw: ReturnType<typeof makeSw>, payload: unknown): Promise<unknown> {
    let promise: Promise<unknown> | undefined;
    sw.handlers.push({
        data: payload === undefined ? null : { json: () => payload },
        waitUntil: (p: Promise<unknown>) => {
            promise = p;
        },
    } as never);
    return promise ?? Promise.resolve();
}

function fireNotificationClick(
    sw: ReturnType<typeof makeSw>,
    url: string,
): Promise<unknown> {
    let promise: Promise<unknown> | undefined;
    const close = vi.fn();
    sw.handlers.notificationclick({
        notification: { close, data: { url } },
        waitUntil: (p: Promise<unknown>) => {
            promise = p;
        },
    } as never);
    return (promise ?? Promise.resolve()).then(() => expect(close).toHaveBeenCalledOnce());
}

describe('service worker: Web Push', () => {
    it('muestra el aviso con título, cuerpo recortado e iconos locales', async () => {
        const sw = makeSw();
        await firePush(sw, { title: 'ASTS', body: 'Nuevo filing', url: '/alerts', tag: 'alert-1' });
        expect(sw.selfMock.registration.showNotification).toHaveBeenCalledWith('ASTS', {
            body: 'Nuevo filing',
            tag: 'alert-1',
            icon: '/assets/icons/icon-192.png',
            // Badge mono dedicado (la ruta queda pineada: Android dibuja el
            // badge solo con el canal alfa y el icono normal es opaco).
            badge: '/assets/icons/badge-96.png',
            data: { url: '/alerts' },
        });
    });

    it('sin datos (o JSON roto) avisa con el título por defecto y no explota', async () => {
        const sw = makeSw();
        await firePush(sw, undefined);
        expect(sw.selfMock.registration.showNotification).toHaveBeenCalledWith('GerarAI', expect.objectContaining({ data: { url: '/alerts' } }));
        sw.selfMock.registration.showNotification.mockClear();
        // JSON que no es objeto: el parseo tolera y cae a los valores por defecto.
        sw.handlers.push({
            data: { json: () => 42 },
            waitUntil: (p: Promise<unknown>) => void p,
        } as never);
        await new Promise((r) => setTimeout(r, 0));
        expect(sw.selfMock.registration.showNotification).toHaveBeenCalledWith('GerarAI', expect.objectContaining({ data: { url: '/alerts' } }));
    });

    it('un payload NUNCA abre un sitio externo: url externa o // cae a /alerts', async () => {
        const sw = makeSw();
        await firePush(sw, { title: 'x', body: 'y', url: 'https://evil.example/phish' });
        expect(sw.selfMock.registration.showNotification).toHaveBeenCalledWith('x', expect.objectContaining({ data: { url: '/alerts' } }));
        sw.selfMock.registration.showNotification.mockClear();
        await firePush(sw, { title: 'x', body: 'y', url: '//evil.example/phish' });
        expect(sw.selfMock.registration.showNotification).toHaveBeenCalledWith('x', expect.objectContaining({ data: { url: '/alerts' } }));
    });

    it('al tocar el aviso con la app ya abierta en esa ruta la enfoca, no abre otra', async () => {
        const sw = makeSw();
        const win = { url: `${ORIGIN}/alerts`, focus: vi.fn(() => Promise.resolve(win)) };
        sw.selfMock.clients.matchAll.mockResolvedValue([win]);
        await fireNotificationClick(sw, '/alerts');
        expect(win.focus).toHaveBeenCalledOnce();
        expect(sw.selfMock.clients.openWindow).not.toHaveBeenCalled();
    });

    it('al tocar el aviso sin ventana abre la app en la ruta del aviso (origen propio)', async () => {
        const sw = makeSw();
        await fireNotificationClick(sw, '/alerts');
        expect(sw.selfMock.clients.openWindow).toHaveBeenCalledWith(`${ORIGIN}/alerts`);
    });
});


it('answers the version message with this worker’s version and does not activate', () => {
    const sw = makeSw();
    const postMessage = vi.fn();
    sw.handlers.message({ data: { type: 'GET_SW_VERSION' }, ports: [{ postMessage }] } as never);
    expect(postMessage).toHaveBeenCalledWith({ type: 'SW_VERSION', version: SW_VERSION });
    expect(sw.selfMock.skipWaiting).not.toHaveBeenCalled();
});
