import { describe, expect, it } from 'vitest';
import { lookupResearchLabel } from '@/lib/research/label-lookup';

const labels = { known: 'research.peers.basisEvidence' } as const;

describe('research label lookups', () => {
    it('returns a translation key only from an explicit entry', () => {
        expect(lookupResearchLabel(labels, 'known')).toBe('research.peers.basisEvidence');
        for (const code of ['provider_v4', 'constructor', 'toString', '__proto__']) {
            expect(lookupResearchLabel(labels, code)).toBeUndefined();
        }
    });
});
