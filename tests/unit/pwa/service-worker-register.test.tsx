import { render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ServiceWorkerRegister from '@/components/pwa/ServiceWorkerRegister';

const original = Object.getOwnPropertyDescriptor(navigator, 'serviceWorker');

afterEach(() => {
    if (original) Object.defineProperty(navigator, 'serviceWorker', original);
    else delete (navigator as unknown as Record<string, unknown>).serviceWorker;
});

describe('ServiceWorkerRegister', () => {
    it('registra /sw.js al hidratar y no pinta nada', () => {
        const register = vi.fn().mockResolvedValue({});
        Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: { register } });
        const { container } = render(<ServiceWorkerRegister />);
        expect(register).toHaveBeenCalledTimes(1);
        expect(register).toHaveBeenCalledWith('/sw.js');
        expect(container).toBeEmptyDOMElement();
    });

    it('un registro rechazado no rompe la app', async () => {
        const register = vi.fn(() => Promise.reject(new Error('denegado')));
        Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: { register } });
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
        const register = vi.fn(() => ({ catch: swallow }));
        Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: { register } });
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
});
