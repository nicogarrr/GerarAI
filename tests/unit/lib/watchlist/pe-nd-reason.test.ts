import { describe, expect, it } from 'vitest';

import { peNdNote } from '@/lib/watchlist/pe-nd-reason';

describe('peNdNote (PER N/D tabla = tarjeta)', () => {
    it('PER positivo válido: sin nota', () => {
        expect(peNdNote({ peRatio: 12.3, peSource: null })).toBeNull();
    });

    it('PER cero o negativo no es un ratio: N/D con el motivo del backend', () => {
        const source = 'PER: N/D: eps_diluted FY2025 = -0.47 (SEC): sin beneficio no hay PER';
        expect(peNdNote({ peRatio: -5, peSource: source })).toEqual({
            key: 'watchlist.page.peNd.loss',
            params: { year: '2025' },
        });
        expect(peNdNote({ peRatio: 0, peSource: source })?.key).toBe('watchlist.page.peNd.loss');
    });

    it('PER no finito sin motivo: cae a la siguiente explicación, no a «válido»', () => {
        expect(peNdNote({ peRatio: Number.NaN, peSource: null, metricsNotApplicable: true }))
            .toEqual({ key: 'watchlist.page.peNotCovered' });
        expect(peNdNote({ peRatio: Number.POSITIVE_INFINITY, peSource: null, timedOut: true }))
            .toEqual({ key: 'watchlist.page.readTimedOut' });
    });
});
