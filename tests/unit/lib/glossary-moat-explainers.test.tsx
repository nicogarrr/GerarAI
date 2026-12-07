import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { GlossaryEntryContent } from '@/components/GlossaryTerm';
import { glossary, glossaryEn, moatGlossaryKey, type GlossaryKey } from '@/lib/glossary';

const MOAT_KEYS = [...new Set(Object.values(moatGlossaryKey))] as GlossaryKey[];

describe('moat glossary explainers', () => {
  it('every moat entry carries advantage, fragility and a generic example in ES and EN', () => {
    for (const key of MOAT_KEYS) {
      for (const book of [glossary, glossaryEn]) {
        expect(book[key].advantages, `${key} advantages`).toBeTruthy();
        expect(book[key].disadvantages, `${key} disadvantages`).toBeTruthy();
        expect(book[key].example, `${key} example`).toBeTruthy();
      }
      expect(glossaryEn[key].advantages).not.toBe(glossary[key].advantages);
      expect(glossaryEn[key].disadvantages).not.toBe(glossary[key].disadvantages);
      expect(glossaryEn[key].example).not.toBe(glossary[key].example);
    }
  });

  it('explainers carry no digits and no real company names', () => {
    // Ningun digito: ni cifra+unidad, ni "2x", ni "el doble" numerico.
    // Nombres de empresa conocidos (los que ya aparecen en otros textos
    // del glosario): el ejemplo ilustra, no afirma hechos de terceros.
    const COMPANY_NAMES = /apple|microsoft|coca-cola|toyota|amazon|google|alphabet|meta|facebook|visa|mastercard|nvidia|tsmc|tesla|netflix|walmart|costco|asml|berkshire|exxon|johnson/i;
    for (const key of MOAT_KEYS) {
      for (const book of [glossary, glossaryEn]) {
        for (const field of ['advantages', 'disadvantages', 'example'] as const) {
          expect(book[key][field], `${key}.${field} digit`).not.toMatch(/\d/);
          expect(book[key][field], `${key}.${field} company`).not.toMatch(COMPANY_NAMES);
        }
      }
    }
  });

  it('renders advantage, fragility and example when the entry has them', () => {
    render(<GlossaryEntryContent entry={{
      term: 'Moat: fixture',
      short: 'Fixture short.',
      advantages: 'Fixture advantage.',
      disadvantages: 'Fixture fragility.',
      example: 'Fixture example.',
    }} />);
    expect(screen.getByText('Fixture short.')).toBeInTheDocument();
    expect(screen.getByText('Fixture advantage.')).toBeInTheDocument();
    expect(screen.getByText('Fixture fragility.')).toBeInTheDocument();
    expect(screen.getByText('Fixture example.')).toBeInTheDocument();
  });

  it('omits the explainer rows for entries without them instead of inventing content', () => {
    const ui = render(<GlossaryEntryContent entry={{ term: 'Fixture', short: 'Only short.' }} />);
    expect(screen.getByText('Only short.')).toBeInTheDocument();
    expect(ui.container.querySelectorAll('p')).toHaveLength(2);
  });
});
