import { act, render, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ColumnToggle from '@/components/tables/ColumnToggle';

afterEach(cleanup);

const COLUMNS = [
    { key: 'ticker', label: 'Ticker', priority: true },
    { key: 'peso', label: 'Peso' },
];

const flushEffectMicrotask = () => act(async () => { await Promise.resolve(); });

const matchMediaStub = (matches: boolean) => (query: string) => ({
    matches, media: query,
    addEventListener: () => {}, removeEventListener: () => {},
    addListener: () => {}, removeListener: () => {}, onchange: null,
    dispatchEvent: () => false,
}) as unknown as MediaQueryList;

describe('ColumnToggle (lote 56): default por entorno, tras la microtarea del efecto', () => {
    it('sin window.matchMedia el default NO oculta nada, ni siquiera tras aplicar el efecto', async () => {
        vi.stubGlobal('matchMedia', undefined);
        const { container } = render(
            <ColumnToggle tableId="lote56" columns={COLUMNS} labels={{ button: 'Columnas', reset: 'Restablecer' }}>
                <table />
            </ColumnToggle>,
        );
        // El default se aplica en queueMicrotask dentro del efecto: sin flush
        // el expect veria el estado inicial SSR y el pin seria vacuo.
        await flushEffectMicrotask();
        expect(container.querySelector('[data-coltoggle="lote56"]')?.getAttribute('data-hidden')).toBe('');
        vi.unstubAllGlobals();
    });

    it('control movil: con matchMedia matches=true el default oculta las NO prioritarias', async () => {
        vi.stubGlobal('matchMedia', matchMediaStub(true));
        const { container } = render(
            <ColumnToggle tableId="lote56m" columns={COLUMNS} labels={{ button: 'Columnas', reset: 'Restablecer' }}>
                <table />
            </ColumnToggle>,
        );
        await flushEffectMicrotask();
        expect(container.querySelector('[data-coltoggle="lote56m"]')?.getAttribute('data-hidden')).toBe('peso');
        vi.unstubAllGlobals();
    });
});
