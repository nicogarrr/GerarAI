import { healthMissingLabel } from '@/lib/research/missing-reason';
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';

import { ValuationSummaryCard } from '@/components/research/ValuationSummaryGrid';
import { LocaleProvider } from '@/lib/i18n/client';
import { valuationSummaryText, piotroskiSignalText, type ValuationSummary } from '@/lib/research/valuation-summary';

// Textos tal cual los mandan financial_health.py, fair_value_service.py y valuation_summary.py.
const SIGNALS: Array<[string, string, string]> = [
  ['roa', 'Gana dinero con lo que tiene', 'Suma 1 punto si el beneficio neto del año es positivo para el tamaño de sus activos'],
  ['cfo', 'Su actividad genera caja', 'Suma 1 punto si el flujo de caja operativo del año es positivo'],
  ['delta_roa', 'Gana más que el año anterior', 'Suma 1 punto si el beneficio sobre activos mejora frente al año anterior'],
  ['accrual', 'La caja respalda el beneficio', 'Suma 1 punto si entra más caja operativa que beneficio declarado (beneficio de calidad, no solo contable)'],
  ['leverage', 'Debe menos a largo plazo', 'Suma 1 punto si la deuda a largo plazo pesa menos sobre sus activos que el año anterior'],
  ['liquidity', 'Puede pagar lo inmediato con más holgura', 'Suma 1 punto si lo que tiene a corto plazo cubre mejor lo que debe a corto plazo que el año anterior'],
  ['issuance', 'No ha emitido acciones nuevas', 'Suma 1 punto si no emitió acciones ordinarias en el año (dato explícito del informe; emitir diluye al accionista)'],
  ['margin', 'Su margen bruto mejora', 'Suma 1 punto si de cada euro vendido le queda más beneficio bruto que el año anterior'],
  ['turnover', 'Vende más con lo que tiene', 'Suma 1 punto si las ventas por cada euro de activos mejoran frente al año anterior'],
];
const FIXED = [
  'Sector sin clasificar',
  'Modelo no aplicable a financieras, REIT o empresas preingresos',
  'Sin ejercicios anuales con fuente',
  'Ejercicio desactualizado o fechas incoherentes',
  'Faltan puntos verificables; no se publica un F-score parcial',
  'Indicadores contables, no recomendación ni probabilidad de quiebra.',
  'Modelo fundamental persistido',
  'Sin valor justo',
  'Motor de valoración',
  'Motor de valoración (orientativo)',
];

const item: ValuationSummary = {
  ticker: 'DEMO', fair_value: { value: 100, currency: 'USD', label: 'Tesis publicada v3 (antigua)', as_of: '2026-10-29', publishable: true, stale: false },
  reverse_dcf: { status: 'ok', required_revenue_growth: .08, as_of: '2026-10-29', source: 'Modelo fundamental persistido', market_price: 80, model_version_id: 1 },
  health: { status: 'not_evaluable', reason: 'Faltan puntos verificables; no se publica un F-score parcial',
    notice: 'Indicadores contables, no recomendación ni probabilidad de quiebra.',
    piotroski: { score: null, evaluated: 1, total: 9, methodology_url: 'https://example.com/p', signals: [
      { id: 'roa', label: SIGNALS[0][1], formula: SIGNALS[0][2], point: 1, missing_input: null, evidence: [] },
      { id: 'cfo', label: SIGNALS[1][1], formula: SIGNALS[1][2], point: null, missing_input: 'denominador no positivo', evidence: [] },
      { id: 'margin', label: SIGNALS[7][1], formula: SIGNALS[7][2], point: null, missing_input: 'gross_profit:FY2024', evidence: [] },
    ] },
    altman: { score: null, status: 'not_evaluable', variant: 'Z_double_prime', reason: 'divisas no comparables', methodology_url: 'https://example.com/a' } },
};

describe('valuation summary in English', () => {
  it('every fixed backend text has an English version and stays as is in Spanish', () => {
    for (const text of FIXED) {
      expect(valuationSummaryText(text, 'en'), text).not.toBe(text);
      expect(valuationSummaryText(text, 'es')).toBe(text);
    }
    expect(valuationSummaryText('Tesis publicada v3 (antigua)', 'en')).toBe('Published thesis v3 (old)');
    expect(valuationSummaryText('Tesis publicada v12', 'en')).toBe('Published thesis v12');
    expect(valuationSummaryText('Tesis publicada v3 · valor esperado', 'en')).toBe('Published thesis v3 · expected value');
    expect(valuationSummaryText('Tesis publicada v2 (antigua) · escenario base', 'en')).toBe('Published thesis v2 (old) · base scenario');
    expect(valuationSummaryText('Tesis publicada v3 · valor esperado', 'es')).toBe('Tesis publicada v3 · valor esperado');
    expect(valuationSummaryText('Texto nuevo', 'en')).toBe('Texto nuevo');
  });

  it('every Piotroski signal has an English label and formula', () => {
    for (const [id, label, formula] of SIGNALS) {
      const en = piotroskiSignalText({ id, label, formula }, 'en');
      expect(en.label, id).not.toBe(label);
      expect(en.formula, id).not.toBe(formula);
      expect(piotroskiSignalText({ id, label, formula }, 'es')).toEqual({ label, formula });
    }
    expect(piotroskiSignalText({ id: 'nuevo', label: 'L', formula: 'F' }, 'en')).toEqual({ label: 'L', formula: 'F' });
  });

  it('missing inputs read in English', () => {
    expect(healthMissingLabel('denominador no positivo', 'en')).toBe('non-positive denominator');
    expect(healthMissingLabel('periodos no comparables', 'en')).toBe('periods not comparable');
    expect(healthMissingLabel('divisas no comparables', 'en')).toBe('currencies not comparable');
    expect(healthMissingLabel('gross_profit:FY2024', 'en')).toMatch(/\(FY 2024\)$/);
    expect(healthMissingLabel('gross_profit:FY2024')).toMatch(/\(ejercicio 2024\)$/);
  });

  it('the card shows no Spanish backend text in English mode', () => {
    render(<LocaleProvider locale="en"><ValuationSummaryCard item={item} quote={{ symbol: 'DEMO', price: 80, currency: 'USD' }} /></LocaleProvider>);
    expect(screen.getByText(/Published thesis v3 \(old\)/)).toBeInTheDocument();
    expect(screen.getByText(/Makes money from what it owns/)).toBeInTheDocument();
    expect(screen.queryByText(/Gana dinero|Su actividad|margen bruto|Faltan puntos|Indicadores contables|Modelo fundamental|Tesis publicada|denominador|divisas|ejercicio/)).not.toBeInTheDocument();
  });
});
