import { render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import ServiceWorkerRegister from '@/components/pwa/ServiceWorkerRegister';

vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));

const toast = vi.fn();
vi.mock('sonner', () => ({ toast: (...args: unknown[]) => toast(...args) }));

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
    toast.mockClear();
});

afterEach(() => {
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
        await new Promise((r) => setTimeout(r, 0));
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
        await new Promise((r) => setTimeout(r, 0));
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
        await new Promise((r) => setTimeout(r, 0));
        expect(toast).not.toHaveBeenCalled(); // aún instalando
        worker.state = 'installed';
        listeners.statechange();
        expect(toast).toHaveBeenCalledOnce();
    });

    it('recarga solo la pestaña que pulsó «Actualizar» cuando el SW nuevo toma el control', async () => {
        const reload = vi.fn();
        Object.defineProperty(window, 'location', {
            configurable: true,
            value: { ...window.location, reload },
        });
        const waiting = { postMessage: vi.fn() };
        const sw = swWithController();
        sw.register.mockResolvedValue({ waiting, addEventListener: vi.fn() });
        render(<ServiceWorkerRegister />);
        await new Promise((r) => setTimeout(r, 0));
        // Sin aceptar: un controllerchange externo no recarga esta pestaña.
        sw.handlers.controllerchange();
        expect(reload).not.toHaveBeenCalled();
        // Tras aceptar aquí sí.
        const options = toast.mock.calls[0][1] as { action: { onClick: () => void } };
        options.action.onClick();
        sw.handlers.controllerchange();
        expect(reload).toHaveBeenCalledOnce();
        // Y solo una vez aunque el evento se repita.
        sw.handlers.controllerchange();
        expect(reload).toHaveBeenCalledOnce();
    });

    it('«Actualizar» sin SW en espera no hace nada', async () => {
        const sw = swWithController();
        // Forzamos el aviso como si hubiera habido uno en espera antes.
        const registration = {
            waiting: { postMessage: vi.fn() },
            addEventListener: vi.fn(),
        };
        sw.register.mockResolvedValue(registration);
        render(<ServiceWorkerRegister />);
        await new Promise((r) => setTimeout(r, 0));
        registration.waiting = null as unknown as { postMessage: ReturnType<typeof vi.fn> };
        const options = toast.mock.calls[0][1] as { action: { onClick: () => void } };
        expect(() => options.action.onClick()).not.toThrow();
    });

    it('al desmontar quita el listener de controllerchange', () => {
        const sw = swWithController();
        const { unmount } = render(<ServiceWorkerRegister />);
        unmount();
        expect(sw.removeEventListener).toHaveBeenCalledWith('controllerchange', expect.any(Function));
    });
});
