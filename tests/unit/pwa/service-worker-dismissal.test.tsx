import { render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import ServiceWorkerRegister from '@/components/pwa/ServiceWorkerRegister';

vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));

const toast = vi.fn();
vi.mock('sonner', () => ({ toast: (...args: unknown[]) => toast(...args) }));

// Con lazyToast el primer toast pasa por un import() dinámico: un solo tick
// no basta. flush espera también a que se asiente el import dinámico.
const flush = async () => {
    await new Promise((r) => setTimeout(r, 0));
    await vi.dynamicImportSettled();
    await new Promise((r) => setTimeout(r, 0));
};

const originalSw = Object.getOwnPropertyDescriptor(navigator, 'serviceWorker');

function setServiceWorker(mock: unknown) {
    Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: mock });
}

class TestChannel {
    port1 = { onmessage: undefined as undefined | ((event: { data: unknown }) => void), close: vi.fn() };
    port2 = { postMessage: (data: unknown) => this.port1.onmessage?.({ data }), close: vi.fn() };
}

type Waiting = { postMessage: ReturnType<typeof vi.fn> };
function worker(version: string): Waiting {
    return { postMessage: vi.fn((request, [port]) => {
        if (request.type === 'GET_SW_VERSION') port.postMessage({ type: 'SW_VERSION', version });
    }) };
}

function renderWithWaiting(waiting: Waiting) {
    const registration = { waiting: waiting as Waiting | null, installing: null, addEventListener: vi.fn(), removeEventListener: vi.fn() };
    const register = vi.fn().mockResolvedValue(registration);
    const sw = { register, controller: {}, addEventListener: vi.fn(), removeEventListener: vi.fn() };
    setServiceWorker(sw);
    return { registration, sw };
}

beforeEach(() => {
    toast.mockClear();
    localStorage.clear();
    vi.stubGlobal('MessageChannel', TestChannel);
});

afterEach(() => {
    if (originalSw) Object.defineProperty(navigator, 'serviceWorker', originalSw);
    else delete (navigator as unknown as Record<string, unknown>).serviceWorker;
    vi.unstubAllGlobals();
});

describe('ServiceWorkerRegister (descarte del aviso por versión)', () => {
    it('dismisses worker A, never script B served mid-deployment', async () => {
        const served = vi.fn(async () => new Response("const SW_VERSION = '2026-12-12.2';"));
        vi.stubGlobal('fetch', served);
        renderWithWaiting(worker('2026-12-10.1'));
        render(<ServiceWorkerRegister />);
        await flush();
        const { cancel } = toast.mock.calls[0][1] as { cancel: { onClick: () => void } };
        cancel.onClick();
        expect(served).not.toHaveBeenCalled();
        expect(localStorage.getItem('gerarai:sw-update-dismissed:2026-12-12.2')).toBeNull();
        expect(localStorage.getItem('gerarai:sw-update-dismissed:2026-12-10.1')).not.toBeNull();
    });

    it.each(['unmount', 'replace', 'activate'])('does not show a version response after %s', async (change) => {
        let reply: () => void = () => { throw new Error('No message'); };
        const waiting = { postMessage: vi.fn((_, [port]) => { reply = () => port.postMessage({ type: 'SW_VERSION', version: 'A' }); }) };
        const { registration, sw } = renderWithWaiting(waiting);
        const view = render(<ServiceWorkerRegister />);
        await flush();
        if (change === 'unmount') view.unmount();
        if (change === 'replace') registration.waiting = worker('B');
        if (change === 'activate') sw.controller = waiting;
        reply();
        await flush();
        expect(toast).not.toHaveBeenCalled();
    });

    it('persists the dismissal when the legacy worker cannot identify itself and suppresses the prompt for 24 h', async () => {
        renderWithWaiting({ postMessage: vi.fn() });
        render(<ServiceWorkerRegister />);
        await new Promise((resolve) => setTimeout(resolve, 360));
        await flush();
        const { cancel } = toast.mock.calls[0][1] as { cancel: { onClick: () => void } };
        cancel.onClick();
        // El descarte sin versión se persiste (clave unknown) en vez de
        // perderse: sin esto el aviso reaparecía en la siguiente carga.
        expect(localStorage.getItem('gerarai:sw-update-dismissed-unknown')).not.toBeNull();
        expect(localStorage.length).toBe(1);

        // Dentro del TTL de 24 h el aviso no vuelve a aparecer.
        toast.mockClear();
        renderWithWaiting({ postMessage: vi.fn() });
        render(<ServiceWorkerRegister />);
        await new Promise((resolve) => setTimeout(resolve, 360));
        await flush();
        expect(toast).not.toHaveBeenCalled();
    });

    it('«Ahora no» persiste el descarte para esa versión del SW', async () => {
        renderWithWaiting(worker('2026-12-10.1'));
        render(<ServiceWorkerRegister />);
        await flush();
        expect(toast).toHaveBeenCalledOnce();
        const cancel = (toast.mock.calls[0][1] as { cancel: { onClick: () => void } }).cancel;
        cancel.onClick();
        expect(localStorage.getItem('gerarai:sw-update-dismissed:2026-12-10.1')).not.toBeNull();
    });

    it('con el descarte guardado la misma versión no avisa; una versión nueva sí', async () => {
        localStorage.setItem('gerarai:sw-update-dismissed:2026-12-10.1', new Date().toISOString());
        renderWithWaiting(worker('2026-12-10.1'));
        const first = render(<ServiceWorkerRegister />);
        await flush();
        expect(toast).not.toHaveBeenCalled();

        // Versión nueva del SW: el aviso vuelve una vez.
        first.unmount();
        toast.mockClear();
        renderWithWaiting(worker('2026-12-11.2'));
        render(<ServiceWorkerRegister />);
        await flush();
        expect(toast).toHaveBeenCalledOnce();
    });
});
