import { describe, expect, it } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';

describe('piotroskiPartialScore', () => {
  it.each([
    ['es', '4 puntos de 5 criterios evaluados (9 en total)'],
    ['en', '4 points from 5 assessed criteria (9 total)'],
  ] as const)('distinguishes observed points from possible criteria (%s)', (locale, expected) => {
    const t = createTranslator(locale);
    expect(t('researchShared.valuationSummary.piotroskiPartialScore', { score: 4, count: 5 })).toBe(expected);
  });

  it('keeps actual zero points distinct from an unassessed criterion', () => {
    const t = createTranslator('en');
    expect(t('researchShared.valuationSummary.piotroskiPartialScore', { score: 0, count: 3 }))
      .toBe('0 points from 3 assessed criteria (9 total)');
  });
});
