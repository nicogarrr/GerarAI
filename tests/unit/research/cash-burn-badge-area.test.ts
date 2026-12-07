import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { thesisCodeLabel } from '@/lib/research/thesis-code-label';
import { RATING_KEYS } from '@/lib/research/rating-keys';

// La etiqueta corta de quema_de_caja la importa thesis-code-label (que llega al
// layout de (root) vía GlobalBrain > ThesisMarkdown) y rating-keys. Si viviera
// en research.json, el área `research` (≈42 KB gzip) caería en /inicio y en
// todas las rutas de (root). Por eso vive en researchShared.
const json = (area: string, lang: 'es' | 'en') => JSON.parse(readFileSync(`lib/i18n/messages/${lang}/${area}.json`, 'utf8'));

describe('etiqueta de quema_de_caja en researchShared', () => {
    it.each([['es', 'quema de caja'], ['en', 'cash burn']] as const)('%s: la clave vive en researchShared y ya no en research', (lang, text) => {
        expect(json('researchShared', lang).cashBurn.badge).toBe(text);
        expect(json('research', lang).cashBurn.badge).toBeUndefined();
        expect(json('research', lang).cashBurn.title).toBeTruthy();
    });
    it('thesis-code-label y rating-keys apuntan a la clave compartida y la etiqueta sigue saliendo', () => {
        expect(thesisCodeLabel('quema_de_caja')).toBe('quema de caja');
        expect(RATING_KEYS.quema_de_caja).toBe('researchShared.cashBurn.badge');
    });
    it('ningún código fuente usa ya research.cashBurn.badge', () => {
        for (const f of ['lib/research/thesis-code-label.ts', 'lib/research/rating-keys.ts', 'components/research/ThesisMemo.tsx', 'components/research/ThesisGenerateButton.tsx', 'app/(root)/research/page.tsx', 'app/(root)/research/[ticker]/tesis/page.tsx']) {
            expect(readFileSync(f, 'utf8'), f).not.toContain('research.cashBurn.badge');
        }
    });
});
