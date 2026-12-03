import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

describe('ficha: la publicada compartida llega al menú de PDF y al audio', () => {
    it('ambos reciben sharedPublishedVersion solo si la tesis visible es compartida y publicada', () => {
        const matches = page.match(/sharedPublishedVersion=\{data\.thesis\?\.shared && data\.thesis\.status === 'published' \? data\.thesis\.version : null\}/g);
        expect(matches?.length).toBe(2);
    });
});
