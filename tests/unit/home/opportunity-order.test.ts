import { expect, it } from 'vitest';
import { compareOpportunities } from '@/lib/overview/dcf-candidates';

it('prioriza vigencia y publicación antes del potencial', () => {
    const rows = [
        { upside: 200, stale: true, publishable: true },
        { upside: 40, publishable: false },
        { upside: 15, publishable: true },
        { upside: 20, publishable: true },
    ];
    expect(rows.sort(compareOpportunities).map(item => item.upside)).toEqual([20, 15, 40, 200]);
});

import { selectDcfCandidates } from '@/lib/overview/dcf-candidates';

it('el radar no quema sondas ni pinta duplicados del mismo símbolo', () => {
    const rows = [
        { symbol: 'AAA', has_fundamentals: false },
        { symbol: 'bbb', has_fundamentals: true },
        { symbol: 'BBB', has_fundamentals: true },
        { symbol: 'CCC', has_fundamentals: true },
        { symbol: 'aaa', has_fundamentals: false },
        { symbol: ' ', has_fundamentals: true },
    ];
    expect(selectDcfCandidates(rows, 6)).toEqual(['bbb', 'CCC', 'AAA']);
    expect(selectDcfCandidates(rows, 2)).toEqual(['bbb', 'CCC']);
});

it('un potencial no finito va al final del radar, nunca a la cabeza', () => {
    const rows = [
        { symbol: 'NAN', upside: Number.NaN, publishable: true },
        { symbol: 'OK', upside: 10, publishable: true },
        { symbol: 'INF', upside: Number.POSITIVE_INFINITY, publishable: true },
    ];
    expect(rows.sort(compareOpportunities).map((item) => item.symbol)).toEqual(['OK', 'INF', 'NAN']);
});
