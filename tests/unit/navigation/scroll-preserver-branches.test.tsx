import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

let pathname = '/research/NVDA';
let search = 'view=valoracion';
let nullParams = false;
vi.mock('next/navigation', () => ({
    usePathname: () => pathname,
    useSearchParams: () => (nullParams ? null : new URLSearchParams(search)),
}));

import { ScrollPreserver } from '@/components/layout/ScrollPreserver';
import { SCROLL_MEMORY_KEY, readScrollMemory } from '@/lib/nav/scroll-memory';

/** Ramas de ScrollPreserver que el test de flujo r5 no recorre. jsdom no hace layout: se simulan scrollY, altura y fotogramas. */
let scrollY = 0;
let docHeight = 4000;
let now = 1_000;
let rafQueue: FrameRequestCallback[] = [];
let navType: string | undefined;
let navThrows = false;

function flushFrames(n = 1) {
    for (let i = 0; i < n; i++) {
        const q = rafQueue;
        rafQueue = [];
        act(() => { for (const cb of q) cb(now); });
    }
}
function advanceMs(total: number, step = 100) {
    for (let e = 0; e < total; e += step) { now += step; flushFrames(1); }
}
function userScrollsTo(y: number) {
    act(() => {
        window.dispatchEvent(new WheelEvent('wheel'));
        scrollY = y;
        window.dispatchEvent(new Event('scroll'));
    });
    flushFrames();
}
function pointerDownOn(el: Element) {
    act(() => { el.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); });
}
function clickLink(href: string) {
    const a = document.createElement('a');
    a.setAttribute('href', href);
    document.body.appendChild(a);
    pointerDownOn(a);
    a.remove();
}
function go(url: string, view: ReturnType<typeof render>) {
    const [p, q = ''] = url.split('?');
    pathname = p; search = q;
    view.rerender(<ScrollPreserver />);
}
const memory = () => readScrollMemory(sessionStorage);

beforeEach(() => {
    sessionStorage.clear();
    pathname = '/research/NVDA'; search = 'view=valoracion'; nullParams = false;
    scrollY = 0; docHeight = 4000; now = 1_000; rafQueue = []; navType = undefined; navThrows = false;
    Object.defineProperty(window, 'scrollY', { configurable: true, get: () => scrollY });
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 844 });
    Object.defineProperty(document.documentElement, 'scrollHeight', { configurable: true, get: () => docHeight });
    vi.spyOn(window, 'scrollTo').mockImplementation(((_x: number, y: number) => {
        scrollY = Math.min(y, Math.max(0, docHeight - 844));
    }) as typeof window.scrollTo);
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => { rafQueue.push(cb); return rafQueue.length; });
    vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {});
    vi.spyOn(performance, 'now').mockImplementation(() => now);
    vi.spyOn(performance, 'getEntriesByType').mockImplementation(() => {
        if (navThrows) throw new Error('sin performance');
        return (navType ? [{ type: navType }] : []) as unknown as PerformanceEntryList;
    });
});
afterEach(() => { vi.restoreAllMocks(); });

describe('ScrollPreserver: memoria y vuelcos', () => {
    it('pagehide vuelca la última posición sin esperar al debounce', () => {
        render(<ScrollPreserver />);
        userScrollsTo(640);
        expect(memory()['/research/NVDA?view=valoracion']).toBeUndefined();
        act(() => { window.dispatchEvent(new Event('pagehide')); });
        expect(memory()['/research/NVDA?view=valoracion']).toBe(640);
    });

    it('visibilitychange vuelca solo al ocultarse la pestaña', () => {
        render(<ScrollPreserver />);
        userScrollsTo(300);
        const state = vi.spyOn(document, 'visibilityState', 'get');
        state.mockReturnValue('visible');
        act(() => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(memory()['/research/NVDA?view=valoracion']).toBeUndefined();
        state.mockReturnValue('hidden');
        act(() => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(memory()['/research/NVDA?view=valoracion']).toBe(300);
    });

    it('el debounce de 150 ms escribe por sí solo y un segundo scroll lo reinicia', () => {
        vi.useFakeTimers();
        try {
            render(<ScrollPreserver />);
            userScrollsTo(100);
            vi.advanceTimersByTime(100);
            userScrollsTo(200);
            vi.advanceTimersByTime(100);
            expect(memory()['/research/NVDA?view=valoracion']).toBeUndefined();
            vi.advanceTimersByTime(60);
            expect(memory()['/research/NVDA?view=valoracion']).toBe(200);
        } finally { vi.useRealTimers(); }
    });

    it('al desmontar vuelca lo pendiente y devuelve scrollRestoration a su valor', () => {
        window.history.scrollRestoration = 'auto';
        const view = render(<ScrollPreserver />);
        expect(window.history.scrollRestoration).toBe('manual');
        userScrollsTo(77);
        view.unmount();
        expect(window.history.scrollRestoration).toBe('auto');
        expect(memory()['/research/NVDA?view=valoracion']).toBe(77);
    });

    it('al desmontar respeta un scrollRestoration previo manual', () => {
        window.history.scrollRestoration = 'manual';
        render(<ScrollPreserver />).unmount();
        expect(window.history.scrollRestoration).toBe('manual');
        window.history.scrollRestoration = 'auto';
    });

    it('si el navegador no tiene scrollRestoration no lo toca', () => {
        const real = Object.getOwnPropertyDescriptor(window, 'history');
        Object.defineProperty(window, 'history', { configurable: true, value: { length: 1 } });
        try {
            expect('scrollRestoration' in window.history).toBe(false);
            expect(() => render(<ScrollPreserver />).unmount()).not.toThrow();
            expect('scrollRestoration' in window.history).toBe(false);
        } finally { if (real) Object.defineProperty(window, 'history', real); }
    });

    it('sin sessionStorage (modo privado) no rompe y no guarda nada', () => {
        vi.spyOn(window, 'sessionStorage', 'get').mockImplementation(() => { throw new Error('bloqueado'); });
        render(<ScrollPreserver />);
        userScrollsTo(500);
        expect(() => act(() => { window.dispatchEvent(new Event('pagehide')); })).not.toThrow();
        vi.restoreAllMocks();
        expect(sessionStorage.getItem(SCROLL_MEMORY_KEY)).toBeNull();
    });

    it('useSearchParams nulo se trata como sin query', () => {
        nullParams = true;
        render(<ScrollPreserver />);
        userScrollsTo(210);
        act(() => { window.dispatchEvent(new Event('pagehide')); });
        expect(memory()['/research/NVDA']).toBe(210);
    });

    it('un scroll con la memoria congelada (enlace tocado) no guarda; un gesto posterior la reactiva', () => {
        render(<ScrollPreserver />);
        userScrollsTo(300);
        clickLink('/research/NVDA/informe');
        const frozen = memory()['/research/NVDA?view=valoracion'];
        expect(frozen).toBe(300);
        act(() => { scrollY = 0; window.dispatchEvent(new Event('scroll')); });
        flushFrames();
        act(() => { window.dispatchEvent(new Event('pagehide')); });
        expect(memory()['/research/NVDA?view=valoracion']).toBe(300);
        // Arrastra para hacer scroll y no navega: touchmove la reactiva.
        act(() => { window.dispatchEvent(new Event('touchmove')); scrollY = 123; window.dispatchEvent(new Event('scroll')); });
        flushFrames();
        act(() => { window.dispatchEvent(new Event('pagehide')); });
        expect(memory()['/research/NVDA?view=valoracion']).toBe(123);
    });
});

describe('ScrollPreserver: enlaces que no restauran', () => {
    const forwardSamePath = (href: string, afterSearch: string) => {
        const view = render(<ScrollPreserver />);
        userScrollsTo(500);
        clickLink(href);
        act(() => { scrollY = 0; });
        go(`/research/NVDA${afterSearch ? '?' + afterSearch : ''}`, view);
        flushFrames(3);
        return view;
    };

    it('mismo path con ancla no restaura', () => {
        forwardSamePath('/research/NVDA?view=valoracion#diario', 'view=tesis');
        expect(window.scrollTo).not.toHaveBeenCalled();
    });

    it('cambio de ?page= no restaura (paginación: se empieza arriba)', () => {
        search = 'page=1';
        forwardSamePath('/research/NVDA?page=2', 'page=2');
        expect(window.scrollTo).not.toHaveBeenCalled();
    });

    it('enlace al mismo path sin query cuando había ?pagina= no restaura', () => {
        search = 'pagina=3';
        forwardSamePath('/research/NVDA', '');
        expect(window.scrollTo).not.toHaveBeenCalled();
    });

    it('?page= con ancla: se lee el query hasta el # y el mismo valor sí restaura', () => {
        search = 'page=2&view=a';
        const view = render(<ScrollPreserver />);
        userScrollsTo(500);
        clickLink('/research/NVDA?page=2&view=b');
        act(() => { scrollY = 0; });
        go('/research/NVDA?page=2&view=b', view);
        flushFrames(3);
        expect(scrollY).toBe(500);
    });

    it('mismo path sin query y sin page restaura', () => {
        search = '';
        const view = render(<ScrollPreserver />);
        userScrollsTo(500);
        clickLink('/research/NVDA');
        act(() => { scrollY = 0; });
        go('/research/NVDA?view=x', view);
        flushFrames(3);
        expect(scrollY).toBe(500);
    });

    it.each(['//evil.example/x', 'https://example.com/research/NVDA', 'mailto:a@b.c', ''])('el enlace %j se ignora (no congela ni guarda)', (href) => {
        render(<ScrollPreserver />);
        userScrollsTo(250);
        clickLink(href);
        expect(memory()['/research/NVDA?view=valoracion']).toBeUndefined();
    });

    it('pointerdown fuera de un enlace se ignora', () => {
        render(<ScrollPreserver />);
        userScrollsTo(250);
        const div = document.createElement('div');
        document.body.appendChild(div);
        pointerDownOn(div);
        div.remove();
        expect(memory()['/research/NVDA?view=valoracion']).toBeUndefined();
    });

    it('pointerdown con objetivo no-elemento (document) se ignora', () => {
        render(<ScrollPreserver />);
        expect(() => act(() => { document.dispatchEvent(new PointerEvent('pointerdown')); })).not.toThrow();
    });

    it('atrás entre anclas no restaura la memoria vieja al abrir otra ruta', () => {
        const oldUrl = window.location.href;
        try {
            sessionStorage.setItem(SCROLL_MEMORY_KEY, JSON.stringify({ '/watchlist': 950 }));
            window.history.replaceState(null, '', '/research/NVDA?view=valoracion#detalle');
            const view = render(<ScrollPreserver />);
            userScrollsTo(420);
            // Como en el navegador, location ya apunta a la entrada elegida
            // al recibir popstate; quitar el hash no cambia los hooks de Next.
            act(() => {
                window.history.replaceState(null, '', '/research/NVDA?view=valoracion');
                window.dispatchEvent(new PopStateEvent('popstate'));
            });
            clickLink('/watchlist');
            act(() => { scrollY = 0; });
            go('/watchlist', view);
            flushFrames(5);
            expect(scrollY).toBe(0);
            expect(window.scrollTo).not.toHaveBeenCalled();
        } finally {
            window.history.replaceState(null, '', oldUrl);
        }
    });

    it('pointerdown con la restauración en curso la cancela y manda el usuario', () => {
        const view = render(<ScrollPreserver />);
        userScrollsTo(900);
        clickLink('/insider');
        go('/insider', view);
        flushFrames(2);
        docHeight = 900;
        act(() => { window.dispatchEvent(new PopStateEvent('popstate')); });
        go('/research/NVDA?view=valoracion', view);
        flushFrames(2);
        clickLink('/watchlist');
        docHeight = 5000;
        flushFrames(10);
        expect(scrollY).toBe(56);
    });
});

describe('ScrollPreserver: recarga y atrás con recarga completa', () => {
    const seed = (y: number) => sessionStorage.setItem(SCROLL_MEMORY_KEY, JSON.stringify({ '/research/NVDA?view=valoracion': y }));

    it.each(['reload', 'back_forward'])('tras %s restaura la posición guardada', (type) => {
        navType = type; seed(900);
        render(<ScrollPreserver />);
        flushFrames(10);
        expect(scrollY).toBe(900);
    });

    it('una navegación normal (navigate) no restaura aunque haya memoria', () => {
        navType = 'navigate'; seed(900);
        render(<ScrollPreserver />);
        flushFrames(10);
        expect(window.scrollTo).not.toHaveBeenCalled();
    });

    it('recarga sin posición guardada, o guardada a 0, no restaura', () => {
        navType = 'reload';
        render(<ScrollPreserver />).unmount();
        seed(0);
        render(<ScrollPreserver />);
        flushFrames(3);
        expect(window.scrollTo).not.toHaveBeenCalled();
    });

    it('sin entradas de navegación o si performance lanza, no restaura ni rompe', () => {
        seed(900);
        render(<ScrollPreserver />).unmount();
        navThrows = true;
        expect(() => render(<ScrollPreserver />)).not.toThrow();
        flushFrames(3);
        expect(window.scrollTo).not.toHaveBeenCalled();
    });

    it('la restauración se rinde sola al tope absoluto de 15 s aunque la página no pare de crecer', () => {
        navType = 'reload'; seed(100_000);
        render(<ScrollPreserver />);
        for (let i = 0; i < 160; i++) { docHeight += 500; advanceMs(100); }
        const y = scrollY;
        docHeight += 50_000;
        advanceMs(500);
        expect(scrollY).toBe(y);
    });

    it('una deriva tras alcanzar el objetivo se corrige y al fin se da por buena', () => {
        navType = 'reload'; seed(900);
        render(<ScrollPreserver />);
        advanceMs(300);
        expect(scrollY).toBe(900);
        scrollY = 932; // anclaje del navegador
        advanceMs(200);
        expect(scrollY).toBe(900);
        advanceMs(4_500);
        scrollY = 5;
        advanceMs(300);
        expect(scrollY).toBe(5); // restauración terminada: ya no pelea
    });

    it('el teclado durante la restauración la corta', () => {
        navType = 'reload'; seed(900); docHeight = 1000;
        render(<ScrollPreserver />);
        flushFrames(2);
        act(() => { window.dispatchEvent(new Event('keydown')); scrollY = 3; });
        docHeight = 5000;
        flushFrames(8);
        expect(scrollY).toBe(3);
    });

    it('desmontar durante una restauración la cancela', () => {
        navType = 'reload'; seed(900); docHeight = 1000;
        const view = render(<ScrollPreserver />);
        flushFrames(2);
        view.unmount();
        scrollY = 4; docHeight = 5000;
        flushFrames(8);
        expect(scrollY).toBe(4);
    });
});
