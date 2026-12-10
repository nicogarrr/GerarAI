import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

let pathname = '/research/NVDA';
let search = 'view=valoracion';
vi.mock('next/navigation', () => ({
    usePathname: () => pathname,
    useSearchParams: () => new URLSearchParams(search),
}));

import { ScrollPreserver } from '@/components/layout/ScrollPreserver';
import { readScrollMemory } from '@/lib/nav/scroll-memory';

let scrollY = 0;
let now = 1_000;
let rafQueue: FrameRequestCallback[] = [];

function flushFrames() {
    const q = rafQueue;
    rafQueue = [];
    act(() => { for (const cb of q) cb(now); });
}

beforeEach(() => {
    sessionStorage.clear();
    pathname = '/research/NVDA'; search = 'view=valoracion';
    scrollY = 0; now = 1_000; rafQueue = [];
    Object.defineProperty(window, 'scrollY', { configurable: true, get: () => scrollY });
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 844 });
    Object.defineProperty(document.documentElement, 'scrollHeight', { configurable: true, get: () => 4000 });
    vi.spyOn(window, 'scrollTo').mockImplementation(((_x: number, y: number) => { scrollY = y; }) as typeof window.scrollTo);
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => { rafQueue.push(cb); return rafQueue.length; });
    // cancel real: el frame cancelado se sustituye por un no-op, así el pin
    // distingue «cancelado» de «ejecutado tras el desmontaje».
    vi.spyOn(window, 'cancelAnimationFrame').mockImplementation((id) => {
        if (typeof id === 'number' && id >= 1 && id <= rafQueue.length) rafQueue[id - 1] = () => {};
    });
    vi.spyOn(performance, 'now').mockImplementation(() => now);
});
afterEach(() => { vi.restoreAllMocks(); });

describe('ScrollPreserver (lote 59): desmontar con un frame de guardado pendiente', () => {
    it('el frame encolado se cancela y no escribe nada tras el desmontaje', () => {
        const cancelSpy = window.cancelAnimationFrame as ReturnType<typeof vi.fn>;
        const view = render(<ScrollPreserver />);
        act(() => {
            scrollY = 300;
            window.dispatchEvent(new Event('scroll'));
        });
        // El frame de `save` queda encolado SIN ejecutar: desmontar aquí es la
        // rama `if (frame) cancelAnimationFrame(frame)` del cleanup.
        view.unmount();
        expect(cancelSpy).toHaveBeenCalled();
        flushFrames();
        expect(readScrollMemory(sessionStorage)['/research/NVDA?view=valoracion']).toBeUndefined();
    });
});
