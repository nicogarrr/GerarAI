import { describe, expect, it } from 'vitest';

import {
  effectivePriceDate,
  summarizeScreenDataDates,
  summarizeScreenerFreshness,
} from '@/lib/screener-freshness';

// Lunes 2026-12-14 10:00 ET: la última sesión exigible es el viernes 11.
const NOW = Date.UTC(2026, 11, 14, 15, 0);
const FRESH = '2026-12-11';
const OLDER = '2026-12-10';

describe('summarizeScreenerFreshness', () => {
  it('mayoría vieja con una fila fresca NO es tabla fresca (antes mandaba la más reciente)', () => {
    const summary = summarizeScreenerFreshness([
      { priceDate: OLDER, sourceLabel: 'Finnhub' },
      { priceDate: OLDER, sourceLabel: 'Finnhub' },
      { priceDate: OLDER, sourceLabel: 'Finnhub' },
      { priceDate: FRESH, sourceLabel: 'Finnhub' },
    ], NOW);
    expect(summary.allFresh).toBe(false);
    expect(summary.fresh).toBe(1);
    expect(summary.older).toBe(3);
    expect(summary.modalDate).toBe(OLDER);
    expect(summary.modalDateCount).toBe(3);
    expect(summary.oldestDate).toBe(OLDER);
    expect(summary.latestDate).toBe(FRESH);
    expect(summary.mixed).toBe(true);
  });

  it('todas en la última sesión: fresca y sin mezcla', () => {
    const summary = summarizeScreenerFreshness([
      { priceDate: FRESH, sourceLabel: 'Yahoo Finance' },
      { priceDate: FRESH, sourceLabel: 'Yahoo Finance' },
    ], NOW);
    expect(summary.allFresh).toBe(true);
    expect(summary.mixed).toBe(false);
    expect(summary.modalSource).toBe('Yahoo Finance');
    expect(summary.modalSourceCount).toBe(2);
  });

  it('filas en vivo sin priceDate se fechan por su timestamp de cotización', () => {
    const fridayCloseEt = Date.UTC(2026, 11, 11, 21, 0) / 1000; // vie 16:00 ET
    const summary = summarizeScreenerFreshness([
      { priceDate: null, priceAsOf: fridayCloseEt, priceTimestampKind: 'quote', sourceLabel: 'Finnhub' },
      { priceDate: null, priceAsOf: fridayCloseEt, priceTimestampKind: 'quote', sourceLabel: 'Finnhub' },
    ], NOW);
    expect(summary.dated).toBe(2);
    expect(summary.allFresh).toBe(true);
    expect(summary.modalDate).toBe(FRESH);
    expect(summary.modalSource).toBe('Finnhub');
  });

  it('fecha futura, de fin de semana o ausente cuenta como no fechada, nunca fresca', () => {
    const summary = summarizeScreenerFreshness([
      { priceDate: '2026-12-15' }, // futura respecto a hoy ET
      { priceDate: '2026-12-12' }, // sábado
      { priceDate: null, priceAsOf: null, priceTimestampKind: 'quote' },
      { priceDate: FRESH },
    ], NOW);
    expect(summary.dated).toBe(1);
    expect(summary.undated).toBe(3);
    expect(summary.allFresh).toBe(false);
    expect(summary.mixed).toBe(true);
  });

  it('no convierte una fecha de calendario imposible ni una cotización futura del mismo día en frescura', () => {
    const summary = summarizeScreenerFreshness([
      { priceDate: '2026-11-31' },
      { priceAsOf: NOW / 1000 + 60, priceTimestampKind: 'quote' },
    ], NOW);
    expect(summary).toMatchObject({ undated: 2, dated: 0, fresh: 0, modalDate: null, allFresh: false });
    expect(effectivePriceDate({ priceAsOf: NOW / 1000, priceTimestampKind: 'quote' }, NOW)).toBe('2026-12-14');
  });

  it('vela diaria sin priceDate no se fecha por su apertura', () => {
    expect(effectivePriceDate(
      { priceDate: null, priceAsOf: Date.UTC(2026, 11, 11, 14, 30) / 1000, priceTimestampKind: 'daily_candle_open' },
      NOW,
    )).toBeNull();
  });

  it('tabla vacía no se declara fresca', () => {
    const summary = summarizeScreenerFreshness([], NOW);
    expect(summary.allFresh).toBe(false);
    expect(summary.modalDate).toBeNull();
  });
});

describe('summarizeScreenDataDates', () => {
  it('rango completo entre filas, con parciales y sin fecha contadas', () => {
    const summary = summarizeScreenDataDates([
      { latest_data_at: '2026-02-01T00:00:00Z', oldest_data_at: '2020-12-31T00:00:00Z' },
      { latest_data_at: '2025-12-31', oldest_data_at: '2025-12-31' },
      { latest_data_at: '2026-01-15', oldest_data_at: null },
      { latest_data_at: null, oldest_data_at: null },
    ]);
    expect(summary).toEqual({
      total: 4,
      oldest: '2020-12-31',
      latest: '2026-02-01',
      undated: 1,
      partial: 1,
      missingLatest: 0,
    });
  });

  it('sin filas no inventa rango', () => {
    expect(summarizeScreenDataDates([])).toEqual({
      total: 0, oldest: null, latest: null, undated: 0, partial: 0, missingLatest: 0,
    });
  });

  it('si nadie declara la fecha más vieja no la rellena con la reciente', () => {
    const summary = summarizeScreenDataDates([
      { latest_data_at: '2026-11-29', oldest_data_at: null },
      { latest_data_at: '2026-11-20', oldest_data_at: null },
    ]);
    expect(summary).toEqual({
      total: 2, oldest: null, latest: '2026-11-29', undated: 0, partial: 2, missingLatest: 0,
    });
  });

  it('si nadie declara la fecha reciente no la rellena con la vieja', () => {
    const summary = summarizeScreenDataDates([
      { latest_data_at: null, oldest_data_at: '2020-01-01' },
      { latest_data_at: '2026-01-01', oldest_data_at: '2021-06-01' },
    ]);
    expect(summary).toEqual({
      total: 2, oldest: '2020-01-01', latest: '2026-01-01', undated: 0, partial: 0, missingLatest: 1,
    });
  });

  it('fecha imposible o par invertido cuenta como sin fecha, nunca entra en el rango', () => {
    const summary = summarizeScreenDataDates([
      // Cumplen el formato YYYY-MM-DD pero no existen en el calendario.
      { latest_data_at: '2026-11-31', oldest_data_at: '2026-02-30' },
      // El extremo viejo es posterior al reciente: rango al revés.
      { latest_data_at: '2020-01-01', oldest_data_at: '2026-01-01' },
      // Un extremo imposible no invalida el otro: queda como parcial.
      { latest_data_at: '2026-11-29', oldest_data_at: '2026-13-01' },
      { latest_data_at: '2025-12-31', oldest_data_at: '2021-06-01' },
    ]);
    expect(summary).toEqual({
      total: 4, oldest: '2021-06-01', latest: '2026-11-29', undated: 2, partial: 1, missingLatest: 0,
    });
  });
});
