import React from 'react';
import { render, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/market/analyst-targets-fetch', () => ({
    fetchListingAnalystTargetsBatch: vi.fn(),
}));

import { fetchListingAnalystTargetsBatch } from '@/lib/market/analyst-targets-fetch';
import { requestCache } from '@/lib/cache/requestCache';
import AnalystTargetLine from '@/components/common/AnalystTargetLine';

const mocked = vi.mocked(fetchListingAnalystTargetsBatch);

const TARGETS = {
    status: 'available', mean: 1000, currency: 'USD', firms: 20, fetchedAt: 1794733200, source: 'Yahoo Finance', note: null,
} as never;

beforeEach(() => {
    requestCache.clear();
    mocked.mockReset();
});

describe('AnalystTargetLine: el title no pinta el proveedor', () => {
    it('declara el caracter no oficial y el detalle por firma, nunca data.source', async () => {
        mocked.mockImplementation(async (items: { symbol: string; quoteSymbol?: string | null }[]) =>
            Object.fromEntries(items.map((it) => [`${it.symbol.toUpperCase()}:${(it.quoteSymbol ?? '').toUpperCase()}`, TARGETS])),
        );
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await waitFor(() => {
            const span = container.querySelector('span[title]');
            expect(span).not.toBeNull();
        });
        const title = container.querySelector('span[title]')!.getAttribute('title')!;
        expect(title).not.toContain('Yahoo');
        expect(title).toContain('Media del consenso · fuente no oficial');
        expect(title).toContain('20 firmas');
        // A18: no oficial + fecha de lectura visibles, no solo en el title.
        const visible = container.querySelector('[data-testid="analyst-target-fetched"]');
        expect(visible?.textContent).toContain('Media del consenso · fuente no oficial');
        expect(visible?.textContent).toContain('obtenido');
    });
});
