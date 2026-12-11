import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import ServiceWorkerRegister from '@/components/pwa/ServiceWorkerRegister';

vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));

const { toast, reload } = vi.hoisted(() => ({ toast: vi.fn(), reload: vi.fn() }));
vi.mock('@/lib/pwa/reload-updated-page', () => ({ reloadUpdatedPage: reload }));
vi.mock('sonner', () => ({ toast: (...args: unknown[]) => toast(...args) }));

// Con lazyToast el primer toast pasa por un import() dinámico: un solo tick
// no basta. flush espera también a que se asiente el import dinámico.
const flush = async () => {
    await new Promise((r) => setTimeout(r, 0));
    await vi.dynamicImportSettled();
    await new Promise((r) => setTimeout(r, 0));
};

const originalSw = Object.getOwnPropertyDescriptor(navigator, 'serviceWorker');

type SwMock = {
    register: ReturnType<typeof vi.fn>;
    controller: unknown;
    addEventListener?: ReturnType<typeof vi.fn>;
    removeEventListener?: ReturnType<typeof vi.fn>;
};

function setServiceWorker(mock: SwMock) {
    Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: mock });
}

function swWithController(): SwMock & { handlers: Record<string, () => void> } {
    const handlers: Record<string, () => void> = {};
    const mock: SwMock & { handlers: Record<string, () => void> } = {
        register: vi.fn().mockResolvedValue({}),
        controller: {},
        handlers,
        addEventListener: vi.fn((type: string, handler: () => void) => {
            handlers[type] = handler;
        }),
        removeEventListener: vi.fn(),
    };
    setServiceWorker(mock);
    return mock;
}

beforeEach(() => {
    vi.stubGlobal('MessageChannel', undefined);
    toast.mockClear();
    reload.mockClear();
});

afterEach(() => {
    vi.unstubAllGlobals();
    if (originalSw) Object.defineProperty(navigator, 'serviceWorker', originalSw);
    else delete (navigator as unknown as Record<string, unknown>).serviceWorker;
});

describe('ServiceWorkerRegister', () => {
    it('registra /sw.js al hidratar y no pinta nada', () => {
        const register = vi.fn().mockResolvedValue({});
        setServiceWorker({ register, controller: undefined });
        const { container } = render(<ServiceWorkerRegister />);
        expect(register).toHaveBeenCalledTimes(1);
        expect(register).toHaveBeenCalledWith('/sw.js');
        expect(container).toBeEmptyDOMElement();
    });

    it('un registro rechazado no rompe la app', async () => {
        const register = vi.fn(() => Promise.reject(new Error('denegado')));
        setServiceWorker({ register, controller: undefined });
        expect(() => render(<ServiceWorkerRegister />)).not.toThrow();
        const unhandled = vi.fn();
        process.on('unhandledRejection', unhandled);
        await new Promise((r) => setTimeout(r, 10));
        process.off('unhandledRejection', unhandled);
        expect(register).toHaveBeenCalledOnce();
        expect(unhandled).not.toHaveBeenCalled();
    });

    it('engancha un catch al registro para no dejar rechazos sin atender', () => {
        const swallow = vi.fn();
        const register = vi.fn(() => ({ then: () => ({ catch: swallow }) }));
        setServiceWorker({ register, controller: undefined });
        render(<ServiceWorkerRegister />);
        expect(swallow).toHaveBeenCalledOnce();
        const handler = swallow.mock.calls[0][0] as () => unknown;
        expect(handler()).toBeUndefined();
    });

    it('sin soporte de service worker no intenta registrar', () => {
        delete (navigator as unknown as Record<string, unknown>).serviceWorker;
        expect('serviceWorker' in navigator).toBe(false);
        const { container } = render(<ServiceWorkerRegister />);
        expect(container).toBeEmptyDOMElement();
    });

    it('con un SW en espera y versión vieja controlando ofrece actualizar', async () => {
        const waiting = { postMessage: vi.fn() };
        const registration = { waiting, addEventListener: vi.fn() };
        const sw = swWithController();
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await flush();
        expect(toast).toHaveBeenCalledOnce();
        const [message, options] = toast.mock.calls[0] as [string, Record<string, unknown>];
        expect(message).toBe('ui.pwa.updateAvailable');
        expect(options.duration).toBe(Infinity);
        // «Actualizar» manda SKIP_WAITING al SW en espera.
        const action = options.action as { label: string; onClick: () => void };
        expect(action.label).toBe('ui.pwa.updateAction');
        action.onClick();
        expect(waiting.postMessage).toHaveBeenCalledWith({ type: 'SKIP_WAITING' });
    });

    it('la primera instalación (sin controller previo) no avisa', async () => {
        const registration = { waiting: { postMessage: vi.fn() }, addEventListener: vi.fn() };
        const register = vi.fn().mockResolvedValue(registration);
        setServiceWorker({ register, controller: undefined, addEventListener: vi.fn(), removeEventListener: vi.fn() });
        render(<ServiceWorkerRegister />);
        await flush();
        expect(toast).not.toHaveBeenCalled();
    });

    it('detecta la actualización que llega con la pestaña ya abierta (updatefound)', async () => {
        const sw = swWithController();
        const listeners: Record<string, () => void> = {};
        const worker = {
            state: 'installing',
            addEventListener: vi.fn((type: string, handler: () => void) => {
                listeners[type] = handler;
            }),
        };
        const registration = {
            waiting: null,
            installing: worker,
            addEventListener: vi.fn((type: string, handler: () => void) => {
                if (type === 'updatefound') handler();
            }),
        };
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await flush();
        expect(toast).not.toHaveBeenCalled(); // aún instalando
        worker.state = 'installed';
        Object.assign(registration, { waiting: worker });
        listeners.statechange();
        await flush();
        expect(toast).toHaveBeenCalledOnce();
    });

    it('recarga solo la pestaña que pulsó «Actualizar» cuando el SW nuevo toma el control', async () => {
        const waiting = { postMessage: vi.fn() };
        const sw = swWithController();
        sw.register.mockResolvedValue({ waiting, addEventListener: vi.fn() });
        render(<ServiceWorkerRegister />);
        await flush();
        // Sin aceptar: un controllerchange externo no recarga esta pestaña.
        sw.handlers.controllerchange();
        expect(reload).not.toHaveBeenCalled();
        // Tras aceptar aquí sí.
        const options = toast.mock.calls[0][1] as { action: { onClick: () => void } };
        options.action.onClick();
        sw.controller = waiting;
        sw.handlers.controllerchange();
        expect(reload).toHaveBeenCalledOnce();
        // Y solo una vez aunque el evento se repita.
        sw.handlers.controllerchange();
        expect(reload).toHaveBeenCalledOnce();
    });

    it('«Actualizar» sin SW en espera no hace nada', async () => {
        const sw = swWithController();
        // Forzamos el aviso como si hubiera habido uno en espera antes.
        const registration: { waiting: { postMessage: ReturnType<typeof vi.fn> } | null; addEventListener: ReturnType<typeof vi.fn> } = {
            waiting: { postMessage: vi.fn() },
            addEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await flush();
        registration.waiting = null;
        const options = toast.mock.calls[0][1] as { action: { onClick: () => void } };
        expect(() => options.action.onClick()).not.toThrow();
    });

    it('al desmontar quita el listener de controllerchange', () => {
        const sw = swWithController();
        const { unmount } = render(<ServiceWorkerRegister />);
        unmount();
        expect(sw.removeEventListener).toHaveBeenCalledWith('controllerchange', expect.any(Function));
    });

    it('al reejecutarse el efecto (cambio de locale) no apila listeners', async () => {
        const sw = swWithController();
        const registration = {
            waiting: null,
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        const { rerender } = render(<ServiceWorkerRegister />);
        await flush();
        expect(registration.addEventListener.mock.calls.filter((c) => c[0] === 'updatefound')).toHaveLength(1);
        // t cambia de identidad en cada render (mock): fuerza la reejecución.
        rerender(<ServiceWorkerRegister />);
        await flush();
        const added = registration.addEventListener.mock.calls.filter((c) => c[0] === 'updatefound');
        const removed = registration.removeEventListener.mock.calls.filter((c) => c[0] === 'updatefound');
        // Dos pasadas, pero cada una quitó lo suyo: nunca hay dos activos.
        expect(added).toHaveLength(2);
        expect(removed).toHaveLength(1);
        expect(removed[0][1]).toBe(added[0][1]);
    });

    it('la reejecución con SW en espera no duplica el aviso (mismo id de toast)', async () => {
        const sw = swWithController();
        const registration = {
            waiting: { postMessage: vi.fn() },
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        const { rerender } = render(<ServiceWorkerRegister />);
        await flush();
        rerender(<ServiceWorkerRegister />);
        await flush();
        expect(toast).toHaveBeenCalledTimes(2);
        const ids = toast.mock.calls.map((c) => (c[1] as { id: string }).id);
        expect(ids).toEqual(['sw-update-available', 'sw-update-available']);
    });

    it('un cambio de locale durante la instalación NO pierde el aviso de nueva versión', async () => {
        // Regresión reproducida por el auditor: el efecto se reejecuta (cambia
        // t) con un worker "installing" cuyo updatefound ya se disparó. La
        // limpieza quita su statechange; si la nueva pasada solo mira
        // updatefound, el aviso de «nueva versión» se pierde hasta recargar.
        const sw = swWithController();
        const stateHandlers: Array<() => void> = [];
        const worker = {
            state: 'installing',
            addEventListener: vi.fn((type: string, handler: () => void) => {
                if (type === 'statechange') stateHandlers.push(handler);
            }),
            removeEventListener: vi.fn((type: string, handler: () => void) => {
                const index = stateHandlers.indexOf(handler);
                if (index >= 0) stateHandlers.splice(index, 1);
            }),
        };
        const registration = {
            waiting: null,
            installing: worker, // updatefound ya ocurrió antes de montar
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        const { rerender } = render(<ServiceWorkerRegister />);
        await flush();
        // Cambio de locale: limpieza + reejecución con el worker aún instalando.
        rerender(<ServiceWorkerRegister />);
        await flush();
        worker.state = 'installed';
        Object.assign(registration, { waiting: worker });
        // Sin el fix no queda ningún listener vivo tras la reejecución.
        expect(stateHandlers.length).toBeGreaterThan(0);
        for (const handler of [...stateHandlers]) handler();
        await flush();
        expect(toast).toHaveBeenCalledOnce();
    });

    it('al volver a la pestaña visible pide la versión nueva del SW (no espera a las 24 h)', async () => {
        const sw = swWithController();
        const registration = {
            waiting: null,
            installing: null,
            update: vi.fn().mockResolvedValue(undefined),
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await flush();
        act(() => {
            document.dispatchEvent(new Event('visibilitychange'));
        });
        expect(registration.update).toHaveBeenCalledOnce();
    });

    it('con la pestaña oculta no pide actualización', async () => {
        // Solo pisamos la propia propiedad; al restaurar, si no había propia,
        // se borra para que vuelva a verse la del prototipo (jsdom la define).
        const own = Object.getOwnPropertyDescriptor(document, 'visibilityState');
        Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' });
        try {
            const sw = swWithController();
            const registration = {
                waiting: null,
                installing: null,
                update: vi.fn().mockResolvedValue(undefined),
                addEventListener: vi.fn(),
                removeEventListener: vi.fn(),
            };
            sw.register.mockResolvedValue(registration);
            render(<ServiceWorkerRegister />);
            await flush();
            act(() => {
                document.dispatchEvent(new Event('visibilitychange'));
            });
            expect(registration.update).not.toHaveBeenCalled();
        } finally {
            if (own) Object.defineProperty(document, 'visibilityState', own);
            else delete (document as unknown as Record<string, unknown>).visibilityState;
        }
    });

    it('el chequeo tiene cortafuegos de 60 s: alternar pestañas no martillea la red', async () => {
        const sw = swWithController();
        const registration = {
            waiting: null,
            installing: null,
            update: vi.fn().mockResolvedValue(undefined),
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await flush();
        act(() => {
            document.dispatchEvent(new Event('visibilitychange'));
            document.dispatchEvent(new Event('visibilitychange'));
        });
        expect(registration.update).toHaveBeenCalledOnce();
        // Pasados 61 s, la siguiente vuelta sí vuelve a pedir.
        const now = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 61_000);
        try {
            act(() => {
                document.dispatchEvent(new Event('visibilitychange'));
            });
            expect(registration.update).toHaveBeenCalledTimes(2);
        } finally {
            now.mockRestore();
        }
    });

    it('al desmontar también quita el listener de visibilitychange', async () => {
        const sw = swWithController();
        const registration = {
            waiting: null,
            installing: null,
            update: vi.fn().mockResolvedValue(undefined),
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        const removeSpy = vi.spyOn(document, 'removeEventListener');
        const { unmount } = render(<ServiceWorkerRegister />);
        await flush();
        unmount();
        expect(removeSpy).toHaveBeenCalledWith('visibilitychange', expect.any(Function));
        removeSpy.mockRestore();
    });

    it('al desmontar también quita los listeners del worker en instalación', async () => {
        const sw = swWithController();
        const worker = {
            state: 'installing',
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        const registration = {
            waiting: null,
            installing: worker,
            addEventListener: vi.fn((type: string, handler: () => void) => {
                if (type === 'updatefound') handler();
            }),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        const { unmount } = render(<ServiceWorkerRegister />);
        await flush();
        unmount();
        expect(worker.removeEventListener).toHaveBeenCalledWith('statechange', expect.any(Function));
        expect(registration.removeEventListener).toHaveBeenCalledWith('updatefound', expect.any(Function));
    });
});

describe('ServiceWorkerRegister (guardas residuales)', () => {
    it('la PRIMERA instalación (statechange a installed sin controller) no avisa', async () => {
        const sw = swWithController();
        sw.controller = null; // primera instalación: nadie controla aún
        const listeners: Record<string, () => void> = {};
        const worker = {
            state: 'installing',
            addEventListener: vi.fn((type: string, handler: () => void) => {
                listeners[type] = handler;
            }),
        };
        const registration = {
            waiting: null,
            installing: worker,
            addEventListener: vi.fn((type: string, handler: () => void) => {
                if (type === 'updatefound') handler();
            }),
        };
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await flush();
        worker.state = 'installed';
        listeners.statechange();
        expect(toast).not.toHaveBeenCalled();
    });

    it('un updatefound sin worker en instalación no rompe ni avisa', async () => {
        const sw = swWithController();
        const registration = {
            waiting: null,
            installing: null,
            addEventListener: vi.fn((type: string, handler: () => void) => {
                if (type === 'updatefound') handler();
            }),
        };
        sw.register.mockResolvedValue(registration);
        const unhandled = vi.fn();
        process.on('unhandledRejection', unhandled);
        render(<ServiceWorkerRegister />);
        await new Promise((r) => setTimeout(r, 10));
        process.off('unhandledRejection', unhandled);
        expect(registration.addEventListener).toHaveBeenCalledWith('updatefound', expect.any(Function));
        expect(unhandled).not.toHaveBeenCalled();
        expect(toast).not.toHaveBeenCalled();
    });
});

describe('ServiceWorkerRegister (callbacks de no-op)', () => {
    it('«Ahora no» del aviso de actualización es un no-op seguro', async () => {
        const sw = swWithController();
        const registration = {
            waiting: { postMessage: vi.fn() },
            installing: null,
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await flush();
        expect(toast).toHaveBeenCalledOnce();
        const cancel = (toast.mock.calls[0][1] as { cancel: { onClick: () => void } }).cancel;
        expect(() => cancel.onClick()).not.toThrow();
        expect(cancel.onClick()).toBeUndefined();
        expect(registration.waiting.postMessage).not.toHaveBeenCalled();
    });

    it('un update() rechazado al volver a la pestaña se traga sin romper', async () => {
        const sw = swWithController();
        const swallow = vi.fn();
        const registration = {
            waiting: null,
            installing: null,
            update: vi.fn(() => ({ catch: swallow })),
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await flush();
        act(() => {
            document.dispatchEvent(new Event('visibilitychange'));
        });
        expect(registration.update).toHaveBeenCalledOnce();
        expect(swallow).toHaveBeenCalledOnce(); // sin el .catch el rechazo queda sin atender
        expect(swallow.mock.calls[0][0]()).toBeUndefined();
    });
});
