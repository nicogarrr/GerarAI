import { describe, expect, it } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';

// Formato único X/9 en todas las superficies (auditoría 15-dic-2026: se
// mezclaba «8 de 8» con «5/9» y el denominador parecía cambiar). El primer
// X/9 es la nota sobre el total de criterios; el segundo, cuántos se
// pudieron evaluar.
describe('piotroskiPartialScore', () => {
  it.each([
    ['es', '4/9 · 5/9 criterios evaluados'],
    ['en', '4/9 · 5/9 criteria assessed'],
  ] as const)('distinguishes observed points from possible criteria (%s)', (locale, expected) => {
    const t = createTranslator(locale);
    expect(t('researchShared.valuationSummary.piotroskiPartialScore', { score: 4, count: 5 })).toBe(expected);
  });

  it('keeps actual zero points distinct from an unassessed criterion', () => {
    const t = createTranslator('en');
    expect(t('researchShared.valuationSummary.piotroskiPartialScore', { score: 0, count: 3 }))
      .toBe('0/9 · 3/9 criteria assessed');
  });
});
