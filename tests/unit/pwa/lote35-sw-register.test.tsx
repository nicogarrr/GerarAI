import { render, act, cleanup } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

vi.mock('@/lib/lazy-toast', () => ({
    lazyToast: { message: vi.fn(), warning: vi.fn(), error: vi.fn(), success: vi.fn() },
}));

import { lazyToast } from '@/lib/lazy-toast';
import ServiceWorkerRegister from '@/components/pwa/ServiceWorkerRegister';

const toastMessage = vi.mocked(lazyToast.message);

type Handler = () => void;

function fakeWorker(state: string) {
    const handlers = new Map<string, Handler>();
    return {
        state,
        handlers,
        postMessage: vi.fn(),
        addEventListener: (t: string, h: Handler) => handlers.set(t, h),
        removeEventListener: (t: string) => handlers.delete(t),
        fire: (t: string) => handlers.get(t)?.(),
    };
}

function fakeRegistration(opts: { waiting?: ReturnType<typeof fakeWorker> | null; installing?: ReturnType<typeof fakeWorker> | null } = {}) {
    const handlers = new Map<string, Handler>();
    return {
        waiting: opts.waiting ?? null,
        installing: opts.installing ?? null,
        handlers,
        update: vi.fn(async () => {}),
        addEventListener: (t: string, h: Handler) => handlers.set(t, h),
        removeEventListener: (t: string) => handlers.delete(t),
        fire: (t: string) => handlers.get(t)?.(),
    };
}

let swc: {
    controller: object | null;
    handlers: Map<string, Handler>;
    register: ReturnType<typeof vi.fn>;
    addEventListener: (t: string, h: Handler) => void;
    removeEventListener: (t: string) => void;
    fire: (t: string) => void;
};

let reloads: string[];
const jsdomRef = (globalThis as Record<string, unknown>).jsdom as {
    virtualConsole: { on: (event: string, fn: (err: unknown) => void) => void };
};

beforeEach(() => {
    vi.stubGlobal('MessageChannel', undefined);
    vi.clearAllMocks();
    reloads = [];
    // jsdom no recarga de verdad: window.location.reload() emite un jsdomError
    // «Not implemented: navigation» en la consola virtual, y vitest expone la
    // instancia JSDOM en globalThis. Ese evento es la observacion empirica del
    // intento de recarga (el metodo no es redefinible en Location).
    jsdomRef.virtualConsole.on('jsdomError', (err) => {
        const message = String((err as { message?: string }).message);
        if (message.includes('Not implemented: navigation')) reloads.push(message);
    });
    swc = {
        controller: null,
        handlers: new Map(),
        register: vi.fn(),
        addEventListener: (t, h) => swc.handlers.set(t, h),
        removeEventListener: (t) => swc.handlers.delete(t),
        fire: (t) => swc.handlers.get(t)?.(),
    };
    Object.defineProperty(navigator, 'serviceWorker', { value: swc, configurable: true });
});

afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    delete (navigator as { serviceWorker?: unknown }).serviceWorker;
});

describe('ServiceWorkerRegister (lote 35)', () => {
    it('registra /sw.js al hidratar y no avisa en la primera instalacion (sin controller previo)', async () => {
        const reg = fakeRegistration({ waiting: fakeWorker('installed') });
        swc.register.mockResolvedValue(reg);
        render(<ServiceWorkerRegister />);
        await act(async () => {});
        expect(swc.register).toHaveBeenCalledWith('/sw.js');
        expect(toastMessage).not.toHaveBeenCalled();
    });

    it('con un SW en espera y la pestaña controlada ofrece «Actualizar»; aceptar manda SKIP_WAITING y recarga al cambiar el controller', async () => {
        const waiting = fakeWorker('installed');
        const reg = fakeRegistration({ waiting });
        swc.controller = {};
        swc.register.mockResolvedValue(reg);
        render(<ServiceWorkerRegister />);
        await act(async () => {});
        expect(toastMessage).toHaveBeenCalledTimes(1);
        const options = toastMessage.mock.calls[0][1] as { id?: string; action?: { onClick: () => void } };
        expect(options.id).toBe('sw-update-available');
        act(() => options.action!.onClick());
        expect(waiting.postMessage).toHaveBeenCalledWith({ type: 'SKIP_WAITING' });
        expect(reloads).toHaveLength(0);
        swc.controller = waiting;
        act(() => swc.fire('controllerchange'));
        expect(reloads.length).toBeGreaterThan(0);
    });

    it('una pestaña que no acepto no se recarga sola cuando el SW nuevo toma el control', async () => {
        const reg = fakeRegistration({ waiting: fakeWorker('installed') });
        swc.controller = {};
        swc.register.mockResolvedValue(reg);
        render(<ServiceWorkerRegister />);
        await act(async () => {});
        expect(toastMessage).toHaveBeenCalledTimes(1);
        act(() => swc.fire('controllerchange'));
        expect(reloads).toHaveLength(0);
    });

    it('un updatefound posterior instala el worker y avisa cuando queda installed con la pestaña controlada', async () => {
        const installing = fakeWorker('installing');
        const reg = fakeRegistration({ installing: null });
        swc.controller = {};
        swc.register.mockResolvedValue(reg);
        render(<ServiceWorkerRegister />);
        await act(async () => {});
        expect(toastMessage).not.toHaveBeenCalled();
        (reg as { installing: unknown }).installing = installing;
        act(() => reg.fire('updatefound'));
        installing.state = 'installed';
        reg.waiting = installing;
        await act(async () => installing.fire('statechange'));
        expect(toastMessage).toHaveBeenCalledTimes(1);
    });

    it('al volver a la pestaña pide la version nueva, con cortafuegos de 60 s', async () => {
        const reg = fakeRegistration();
        swc.register.mockResolvedValue(reg);
        render(<ServiceWorkerRegister />);
        await act(async () => {});
        expect(reg.update).not.toHaveBeenCalled();
        await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(reg.update).toHaveBeenCalledTimes(1);
        await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(reg.update).toHaveBeenCalledTimes(1);
    });
});
