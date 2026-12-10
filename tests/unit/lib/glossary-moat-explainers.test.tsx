import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { GlossaryEntryContent } from '@/components/GlossaryTerm';
import { glossaryEntry, moatGlossaryKey, type GlossaryKey } from '@/lib/glossary';
import { createTranslator } from '@/lib/i18n/translate';

const esT = createTranslator('es');
const enT = createTranslator('en');
const MOAT_KEYS = [...new Set(Object.values(moatGlossaryKey))] as GlossaryKey[];

describe('moat glossary explainers', () => {
  it('every moat entry carries advantage, fragility and a generic example in ES and EN', () => {
    for (const key of MOAT_KEYS) {
      const es = glossaryEntry(key, esT);
      const en = glossaryEntry(key, enT);
      for (const book of [es, en]) {
        expect(book.advantages, `${key} advantages`).toBeTruthy();
        expect(book.disadvantages, `${key} disadvantages`).toBeTruthy();
        expect(book.example, `${key} example`).toBeTruthy();
      }
      expect(en.advantages).not.toBe(es.advantages);
      expect(en.disadvantages).not.toBe(es.disadvantages);
      expect(en.example).not.toBe(es.example);
    }
  });

  it('explainers carry no digits and no real company names', () => {
    // Ningun digito: ni cifra+unidad, ni "2x", ni "el doble" numerico.
    // Nombres de empresa conocidos (los que ya aparecen en otros textos
    // del glosario): el ejemplo ilustra, no afirma hechos de terceros.
    const COMPANY_NAMES = /apple|microsoft|coca-cola|toyota|amazon|google|alphabet|meta|facebook|visa|mastercard|nvidia|tsmc|tesla|netflix|walmart|costco|asml|berkshire|exxon|johnson/i;
    for (const key of MOAT_KEYS) {
      for (const book of [glossaryEntry(key, esT), glossaryEntry(key, enT)]) {
        for (const field of ['advantages', 'disadvantages', 'example'] as const) {
          expect(book[field], `${key}.${field} digit`).not.toMatch(/\d/);
          expect(book[field], `${key}.${field} company`).not.toMatch(COMPANY_NAMES);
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
