import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { JourneyHelpLink } from '@/components/help/JourneyHelpLink';
import { createTranslator } from '@/lib/i18n/translate';

describe('JourneyHelpLink: ayuda en el punto de duda', () => {
  it('enlaza al ancla del recorrido en /help', () => {
    render(<JourneyHelpLink journey="fiscalidad" label="Recorrido: fiscalidad española" />);
    expect(screen.getByRole('link', { name: /fiscalidad española/ })).toHaveAttribute('href', '/help#recorrido-fiscalidad');
  });
  it('las etiquetas contextuales existen en es y en', () => {
    const keys = ['alerts.helpJourney', 'portfolio.whatIf.helpJourney', 'propicks.helpJourney', 'taxes.helpJourney', 'taxes.noReportNext', 'taxes.noReportAction'] as const;
    for (const locale of ['es', 'en'] as const) {
      const t = createTranslator(locale);
      for (const key of keys) expect(t(key), `${locale}:${key}`).not.toContain('helpJourney');
    }
  });
});
