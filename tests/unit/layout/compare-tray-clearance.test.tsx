import { act, cleanup, render } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({ pathname: '/inicio', stocks: [{ symbol: 'NVDA' }] }));
vi.mock('next/navigation', () => ({ usePathname: () => state.pathname }));
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('@/lib/search/saved-stocks', () => ({
    loadCompareStocks: () => state.stocks,
    removeCompareStock: vi.fn(),
    clearCompareStocks: vi.fn(),
    subscribeSavedStocks: () => () => {},
}));
vi.mock('@/lib/search/saved-stocks-sync', () => ({ startSavedStocksSync: () => () => {} }));
vi.mock('@/lib/ui/view-prefs-sync', () => ({ startViewPrefsSync: () => () => {} }));

import CompareTray from '@/components/search/CompareTray';

const height = () => document.documentElement.style.getPropertyValue('--compare-tray-h');

afterEach(() => {
    cleanup();
    state.pathname = '/inicio';
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
});

it('reserva la altura real de la bandeja, se ajusta al envolver y la libera al ir al comparador', () => {
    let onResize: (() => void) | undefined;
    const observe = vi.fn();
    const disconnect = vi.fn();
    vi.stubGlobal('ResizeObserver', class {
        constructor(callback: () => void) { onResize = callback; }
        observe = observe;
        disconnect = disconnect;
    });
    const box = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect');
    box.mockReturnValue({ height: 71.5 } as DOMRect);
    const view = render(<CompareTray />);
    expect(height()).toBe('72px');
    expect(observe).toHaveBeenCalledWith(view.container.querySelector('[data-compare-tray]'), { box: 'border-box' });
    box.mockReturnValue({ height: 164 } as DOMRect);
    act(() => onResize?.());
    expect(height()).toBe('164px');
    state.pathname = '/comparador';
    view.rerender(<CompareTray />);
    expect(height()).toBe('');
    expect(disconnect).toHaveBeenCalledOnce();
});

it('sin ResizeObserver todavía ajusta el hueco al cambiar el viewport y lo limpia al desmontar', () => {
    vi.stubGlobal('ResizeObserver', undefined);
    const box = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect');
    box.mockReturnValue({ height: 90 } as DOMRect);
    const view = render(<CompareTray />);
    expect(height()).toBe('90px');
    box.mockReturnValue({ height: 110 } as DOMRect);
    act(() => window.dispatchEvent(new Event('resize')));
    expect(height()).toBe('110px');
    view.unmount();
    expect(height()).toBe('');
});
