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
