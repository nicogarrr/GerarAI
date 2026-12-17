import { describe, expect, it } from 'vitest';
import {
  selectThesisWatchTickers,
  sortThesisWatchSummaries,
  summarizeThesisWatch,
  thesisWatchPendingKind,
} from '@/lib/home/thesis-watch-summary';

describe('summarizeThesisWatch (hitos Inicio ↔ ficha)', () => {
  it('resume hitos de la misma lectura que pinta la ficha', () => {
    expect(summarizeThesisWatch('NVDA', {
      thesis_version: 4,
      pending_change: true,
      items: [{ label: 'Capacidad Blackwell', state: 'en_plazo' }],
      events: [{
        decision: null, quote: 'capacidad ampliada',
        state_before: 'en_plazo', state_after: 'confirmado',
      }],
    })).toEqual({
      ticker: 'NVDA', version: 4, itemCount: 1, pending: true,
      pendingKind: 'change', firstLabel: 'Capacidad Blackwell',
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

  // Antes Inicio re-derivaba el pendiente de los eventos y la ficha no:
  // un evento sin decidir bastaba en Inicio aunque el backend no
  // declarara pendiente y la ficha no pintara distintivo.
  it('el pendiente lo manda pending_change, no los eventos sueltos', () => {
    const timeline = {
      thesis_version: 1,
      pending_change: false,
      items: [{ label: 'Hito' }],
      events: [{ decision: null }],
    };
    expect(thesisWatchPendingKind(timeline)).toBeNull();
    expect(summarizeThesisWatch('NVDA', timeline)?.pending).toBe(false);
  });

  // Y al revés: pendiente con solo lecturas sin verificar o sin cambio
  // de estado es «pendiente de revisión» en Inicio y en la ficha, no
  // «cambio pendiente de decidir» solo en Inicio.
  it('pendiente sin evento acreditado es revisión, no cambio por decidir', () => {
    for (const event of [
      { decision: null, reading: 'unverified', quote: 'titular', state_before: 'en_plazo', state_after: 'retrasado' },
      { decision: null, reading: 'unchanged', quote: 'titular', state_before: 'en_plazo', state_after: 'en_plazo' },
      { decision: null, quote: '  ', state_before: 'en_plazo', state_after: 'retrasado' },
      { decision: null, quote: 'titular', state_before: 'en_plazo', state_after: 'en_plazo' },
    ]) {
      expect(thesisWatchPendingKind({ pending_change: true, events: [event] })).toBe('review');
    }
    expect(thesisWatchPendingKind({
      pending_change: true,
      events: [{
        decision: null, quote: 'cita exacta',
        state_before: 'en_plazo', state_after: 'retrasado',
      }],
    })).toBe('change');
  });

  it('seguimiento apagado y sin hitos no pinta fila en Inicio, como en la ficha', () => {
    expect(summarizeThesisWatch('NVDA', {
      enabled: false, thesis_version: 1, pending_change: true, items: [],
    })).toBeNull();
    expect(summarizeThesisWatch('NVDA', {
      enabled: false, thesis_version: 1, items: [{ label: 'Hito' }],
    })?.itemCount).toBe(1);
  });
});

describe('selectThesisWatchTickers (alcance declarado en Inicio)', () => {
  it('declara el tope en vez de contar menos tesis en silencio', () => {
    const tickers = Array.from({ length: 12 }, (_, i) => `T${i}`);
    expect(selectThesisWatchTickers(tickers, 8)).toEqual({
      selected: tickers.slice(0, 8), total: 12, truncated: true,
    });
  });

  it('duplicados por caja o espacios cuentan una vez', () => {
    expect(selectThesisWatchTickers(['nvda', ' NVDA ', 'msft', ''], 8)).toEqual({
      selected: ['NVDA', 'MSFT'], total: 2, truncated: false,
    });
    expect(selectThesisWatchTickers(null, 8)).toEqual({
      selected: [], total: 0, truncated: false,
    });
  });
});
