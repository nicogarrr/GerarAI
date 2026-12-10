import { render, waitFor, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ColumnToggle from '@/components/tables/ColumnToggle';

afterEach(cleanup);

const COLUMNS = [
    { key: 'ticker', label: 'Ticker', priority: true },
    { key: 'peso', label: 'Peso' },
];

describe('ColumnToggle (lote 56): entorno sin matchMedia', () => {
    it('sin window.matchMedia el default no oculta nada (modo escritorio seguro)', async () => {
        vi.stubGlobal('matchMedia', undefined);
        const { container } = render(
            <ColumnToggle tableId="lote56" columns={COLUMNS} labels={{ button: 'Columnas', reset: 'Restablecer' }}>
                <table />
            </ColumnToggle>,
        );
        await waitFor(() => {
            expect(container.querySelector('[data-coltoggle="lote56"]')?.getAttribute('data-hidden')).toBe('');
        });
        vi.unstubAllGlobals();
    });
});
