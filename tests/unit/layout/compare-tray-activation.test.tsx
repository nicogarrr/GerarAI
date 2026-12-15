import { render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

const fixture = vi.hoisted(() => ({ symbols: ['NVDA'] }));
vi.mock('next/navigation', () => ({ usePathname: () => '/inicio' }));
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('@/lib/search/saved-stocks', () => ({
    loadCompareStocks: () => fixture.symbols.map(symbol => ({ symbol })),
    removeCompareStock: vi.fn(),
    clearCompareStocks: vi.fn(),
    subscribeSavedStocks: () => () => {},
}));
vi.mock('@/lib/search/saved-stocks-sync', () => ({ startSavedStocksSync: () => () => {} }));
vi.mock('@/lib/ui/view-prefs-sync', () => ({ startViewPrefsSync: () => () => {} }));

import CompareTray from '@/components/search/CompareTray';

afterEach(() => { fixture.symbols = ['NVDA']; });

it('con una empresa no deja un enlace activable y explica por qué', () => {
    render(<CompareTray />);
    expect(screen.queryByRole('link', { name: 'ui.compare.trayOpen' })).toBeNull();
    const disabled = screen.getByRole('button', { name: 'ui.compare.trayOpen' });
    expect(disabled).toBeDisabled();
    expect(disabled).toHaveAccessibleDescription('ui.compare.trayHint');
});

it('con dos empresas mantiene un único enlace al comparador con los símbolos exactos', () => {
    fixture.symbols = ['NVDA', 'ASML.AS'];
    render(<CompareTray />);
    expect(screen.getByRole('link', { name: 'ui.compare.trayOpen' })).toHaveAttribute('href', '/comparador?symbols=NVDA%2CASML.AS');
    expect(screen.queryByRole('button', { name: 'ui.compare.trayOpen' })).toBeNull();
    expect(screen.queryByText('ui.compare.trayHint')).toBeNull();
});
