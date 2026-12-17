import { describe, expect, it } from 'vitest';
import { sortThesisWatchSummaries, summarizeThesisWatch } from '@/lib/home/thesis-watch-summary';

describe('summarizeThesisWatch (hitos Inicio ↔ ficha)', () => {
  it('resume hitos de la misma lectura que pinta la ficha', () => {
    expect(summarizeThesisWatch('NVDA', {
      thesis_version: 4,
      pending_change: true,
      items: [{ label: 'Capacidad Blackwell', state: 'en_plazo' }],
      events: [{ decision: null }],
    })).toEqual({
      ticker: 'NVDA', version: 4, itemCount: 1, pending: true, firstLabel: 'Capacidad Blackwell',
    });
  });

  it('sin tesis, sin hitos y sin pendiente no pinta tarjeta vacía', () => {
    expect(summarizeThesisWatch('NVDA', null)).toBeNull();
    expect(summarizeThesisWatch('NVDA', { thesis_version: null, items: [] })).toBeNull();
    expect(summarizeThesisWatch('NVDA', { thesis_version: 2, items: [], events: [] })).toBeNull();
  });

  it('pendiente sin hitos también se muestra y manda en el orden', () => {
    const pending = summarizeThesisWatch('ZZZ', { thesis_version: 1, pending_change: true, items: [] });
    const calm = summarizeThesisWatch('AAA', {
      thesis_version: 1, items: [{ label: 'Hito', needs_review: true }],
    });
    expect(pending?.pending).toBe(true);
    expect(sortThesisWatchSummaries([calm!, pending!]).map((row) => row.ticker)).toEqual(['ZZZ', 'AAA']);
  });
});
