import { describe, expect, it } from 'vitest';

import { alertSourceLabel } from '@/lib/alerts/source-label';

const base = { sourceUrl: null, eventForm: null, eventDateSource: null };

describe('alertSourceLabel', () => {
  it('filing SEC con formulario: SEC EDGAR (form)', () => {
    expect(alertSourceLabel({ ...base, sourceUrl: 'https://www.sec.gov/Archives/edgar/data/1/2.htm', eventForm: '8-K' }))
      .toBe('SEC EDGAR (8-K)');
  });

  it('noticia: el dominio del documento enlazado, sin www', () => {
    expect(alertSourceLabel({ ...base, sourceUrl: 'https://www.reuters.com/markets/x' }))
      .toBe('reuters.com');
  });

  it('sin URL pero con formulario consta la SEC; sin nada, null (no se inventa)', () => {
    expect(alertSourceLabel({ ...base, eventForm: '10-Q' })).toBe('SEC (10-Q)');
    expect(alertSourceLabel(base)).toBeNull();
  });

  it('GDELT solo como agregador de primera detección; URL no http se descarta', () => {
    expect(alertSourceLabel({ ...base, eventDateSource: 'gdelt_first_seen' })).toBe('GDELT');
    expect(alertSourceLabel({ ...base, sourceUrl: 'file:///local' })).toBeNull();
    expect(alertSourceLabel({ ...base, sourceUrl: 'no es url' })).toBeNull();
  });
});

describe('alertSourceLabel: fuente declarada', () => {
  it('el nombre declarado manda sobre el dominio; SEC EDGAR no se pisa', () => {
    expect(alertSourceLabel({ ...base, sourceUrl: 'https://www.reuters.com/x', sourceName: 'Reuters' }))
      .toBe('Reuters');
    expect(alertSourceLabel({ ...base, sourceName: 'CNMV' })).toBe('CNMV');
    expect(alertSourceLabel({ ...base, sourceUrl: 'https://www.sec.gov/x', sourceName: 'SEC', eventForm: '8-K' }))
      .toBe('SEC EDGAR (8-K)');
    expect(alertSourceLabel({ ...base, sourceName: '  ' })).toBeNull();
  });

  it('noticia sobre un filing: el medio no hereda el formulario SEC', () => {
    // El enlace manda: abrirlo lleva al medio, no a EDGAR, así que ni
    // «fool.com (8-K)» ni un nombre declarado «SEC EDGAR» desmentido
    // por el dominio pueden presentarlo como filing oficial.
    expect(alertSourceLabel({ ...base, sourceUrl: 'https://www.fool.com/investing/x', eventForm: '8-K' }))
      .toBe('fool.com');
    expect(alertSourceLabel({
      ...base, sourceUrl: 'https://cryptoprowl.com/x', eventForm: '8-K', sourceName: 'SEC EDGAR',
    })).toBe('cryptoprowl.com');
    expect(alertSourceLabel({
      ...base, sourceUrl: 'https://www.fool.com/x', eventForm: '8-K', sourceName: 'Motley Fool',
    })).toBe('Motley Fool');
  });

  it('enmienda y variantes del formulario se normalizan en EDGAR', () => {
    expect(alertSourceLabel({ ...base, sourceUrl: 'https://www.sec.gov/Archives/x', eventForm: '8-k/a' }))
      .toBe('SEC EDGAR (8-K/A)');
    expect(alertSourceLabel({ ...base, eventForm: 'Form 10-q' })).toBe('SEC (10-Q)');
    expect(alertSourceLabel({ ...base, eventForm: 'nota de prensa' })).toBeNull();
  });
});
