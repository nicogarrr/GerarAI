import { describe, expect, it } from 'vitest';

import {
  baseAssumptionsText,
  blockerLabel,
  dcfReconciliationView,
  dcfSensitivityView,
  revenueBaseText,
  reverseDcfText,
  scenarioNotesList,
  scenarioWarningLines,
  waccSourceLabel,
} from '@/lib/research/valuation-display';

describe('blockerLabel', () => {
  it('explica traceable_wacc como falta (no como presencia)', () => {
    expect(blockerLabel('traceable_wacc')).toBe('WACC sin cálculo trazable');
    expect(blockerLabel('traceable_wacc', 'en')).toBe('WACC without a traceable calculation');
    expect(blockerLabel('forecast_is_not_the_driver', 'en')).not.toBe(blockerLabel('forecast_is_not_the_driver'));
    expect(blockerLabel('otro_motivo', 'en')).toBe('otro_motivo');
    expect(blockerLabel('traceable_wacc')).not.toContain('por defecto');
  });
  it.each(['consenso_sin_conciliar', 'impulsor_material_sin_tratar', 'inventario_impulsores_no_verificable', 'declared_input_default', 'inferred_sector_input'])('traduce %s en ambos idiomas sin devolver ids', (id) => {
    expect(blockerLabel(id, 'es')).not.toBe(id);
    expect(blockerLabel(id, 'en')).not.toBe(id);
    expect(blockerLabel(id, 'en')).not.toBe(blockerLabel(id, 'es'));
    expect(blockerLabel(id, 'es')).not.toContain('research.');
  });
  it('mantiene ids desconocidos tal cual', () => {
    expect(blockerLabel('otro_motivo')).toBe('otro_motivo');
  });
});

describe('waccSourceLabel', () => {
  it('traduce las fuentes conocidas', () => {
    expect(waccSourceLabel('calculated_metric')).toContain('trazables');
    expect(waccSourceLabel('tag_default')).toContain('sin fuente trazable');
    expect(waccSourceLabel('inferred_input')).toContain('inferido');
    // DCF estándar: banda de WACC por capitalización (#4557).
    expect(waccSourceLabel('market_cap_band')).toContain('banda por capitalización');
    expect(waccSourceLabel('market_cap_band', 'en')).toContain('market-cap band');
  });
  it('null sin fuente', () => {
    expect(waccSourceLabel(null)).toBeNull();
    expect(waccSourceLabel(undefined)).toBeNull();
  });
});

describe('reverseDcfText', () => {
  it('ok: crecimiento exigido con base (margen y WACC)', () => {
    const text = reverseDcfText({ status: 'ok', required_revenue_growth: 0.0921, fcf_margin: 0.0107, wacc: 0.09 });
    expect(text).toContain('9,21');
    expect(text).toContain('1,07');
    expect(text).toContain('no es una previsión');
  });
  it('out_of_bounds explicado, sin cifra de crecimiento', () => {
    const text = reverseDcfText({ status: 'out_of_bounds', out_of_bounds: true });
    expect(text).toContain('fuera de rango');
    expect(text).toContain('−25 %');
    expect(text).not.toContain('exige un crecimiento de ingresos del');
  });
  it('not_applicable explicado', () => {
    expect(reverseDcfText({ status: 'not_applicable' })).toContain('no aplicable');
  });
  it('null sin estado ni crecimiento', () => {
    expect(reverseDcfText({})).toBeNull();
    expect(reverseDcfText(null)).toBeNull();
  });
});

describe('baseAssumptionsText', () => {
  const trace = {
    scenarios: { base: { definition: { assumptions: { fcf_margin: 0.0107, revenue_growth: 0.07, terminal_growth: 0.025 } } } },
    periods: { fcf_margin: 'FY2025' },
    wacc: 0.09,
    wacc_source: 'tag_default',
    terminal_source: 'inferred_input',
    revenue_base: { basis: 'ttm', value: 148515000000, period_end: '2025-10-26' },
  };
  it('resume margen con periodo, crecimiento y WACC con fuente', () => {
    const text = baseAssumptionsText(trace);
    expect(text).toContain('margen FCF 1,07');
    expect(text).toContain('FY2025');
    expect(text).toContain('crecimiento de ingresos 7');
    expect(text).toContain('WACC 9');
    expect(text).toContain('sin fuente trazable');
  });
  it('muestra el crecimiento terminal con su fuente y la base de ingresos con fecha', () => {
    const text = baseAssumptionsText(trace);
    expect(text).toContain('crecimiento terminal 2,50');
    expect(text).toContain('inferido');
    expect(text).toContain('ingresos base 148.515.000.000');
    expect(text).toContain('TTM');
    expect(text).toContain('2025-10-26');
  });
  it('la base de ingresos es un número tal cual, nunca dinero', () => {
    expect(revenueBaseText(trace)).not.toContain('$');
    expect(revenueBaseText(trace)).not.toContain('€');
    expect(revenueBaseText(trace)).not.toContain('USD');
    expect(revenueBaseText({ revenue_base: { basis: 'annual', value: 1000, period_end: '2024-12-31' } })).toContain('anual');
    expect(revenueBaseText({ revenue_base: { basis: 'annual', value: 1000 } })).toContain('sin fecha');
    expect(revenueBaseText({ revenue_base: { basis: 'annual' } })).toBeNull();
    expect(revenueBaseText(null)).toBeNull();
  });
  it('null con traza vacía', () => {
    expect(baseAssumptionsText({})).toBeNull();
    expect(baseAssumptionsText(null)).toBeNull();
  });
});

describe('dcfSensitivityView', () => {
  const grid = {
    rows: [
      { revenue_growth: 0.03, values: [{ wacc: 0.08, value_per_share: 100 }, { wacc: 0.09, value_per_share: 90 }, { wacc: 0.1, value_per_share: 80 }] },
      { revenue_growth: 0.07, values: [{ wacc: 0.08, value_per_share: 130 }, { wacc: 0.09, value_per_share: 120 }, { wacc: 0.1, value_per_share: 110 }] },
      { revenue_growth: 0.11, values: [{ wacc: 0.08, value_per_share: 170 }, { wacc: 0.09, value_per_share: 150 }, { wacc: 0.1, value_per_share: 140 }] },
    ],
  };
  it('devuelve columnas WACC y marca la celda central como base', () => {
    const view = dcfSensitivityView(grid);
    expect(view?.waccs).toEqual([0.08, 0.09, 0.1]);
    expect(view?.rows).toHaveLength(3);
    expect(view?.rows[1].cells[1]).toEqual({ value: 120, base: true });
    expect(view?.rows[0].cells[0].base).toBe(false);
  });
  it('admite celdas N/D sin romper el grid', () => {
    const withNull = structuredClone(grid);
    withNull.rows[0].values[2].value_per_share = null;
    expect(dcfSensitivityView(withNull)?.rows[0].cells[2]).toEqual({ value: null, base: false });
  });
  it('null con grid ausente, vacío o incoherente', () => {
    expect(dcfSensitivityView(null)).toBeNull();
    expect(dcfSensitivityView({})).toBeNull();
    expect(dcfSensitivityView({ rows: [] })).toBeNull();
    const mismatched = structuredClone(grid);
    mismatched.rows[2].values = mismatched.rows[2].values.slice(0, 2);
    expect(dcfSensitivityView(mismatched)).toBeNull();
    const badCell = structuredClone(grid);
    badCell.rows[1].values[1].value_per_share = '120';
    expect(dcfSensitivityView(badCell)).toBeNull();
  });
});

describe('scenarioNotesList', () => {
  it('ordena bear/base/bull/expected y omite vacías', () => {
    expect(scenarioNotesList({ expected: 'e', base: '', bear: 'b' })).toEqual(['b', 'e']);
  });
  it('lista vacía sin notas', () => {
    expect(scenarioNotesList(null)).toEqual([]);
    expect(scenarioNotesList({})).toEqual([]);
  });
});

describe('scenarioWarningLines', () => {
  const trace = {
    scenario_set: {
      scenarios: [
        { name: 'bear', warnings: [{ id: 'growth_outside_reference', value: 0.5265, reference_low: -0.15, reference_high: 0.45 }] },
        { name: 'bull', warnings: [{ id: 'margin_above_reference', value: 0.55, reference: 0.5 }] },
        { name: 'base', warnings: [] },
      ],
    },
  };
  it('avisa en español con nombre, valor y referencia', () => {
    const lines = scenarioWarningLines(trace, 'es');
    expect(lines).toHaveLength(2);
    expect(lines[0]).toContain('«bear»');
    expect(lines[0]).toContain('52,65');
    expect(lines[0]).toContain('fuera de la referencia general');
    expect(lines[1]).toContain('«bull»');
    expect(lines[1]).toContain('55');
    expect(lines[1]).toContain('por encima de la referencia general');
  });
  it('avisa en inglés', () => {
    const lines = scenarioWarningLines(trace, 'en');
    expect(lines[0]).toContain('"bear"');
    expect(lines[0]).toContain('52.65');
    expect(lines[0]).toContain('outside the general reference range');
    expect(lines[1]).toContain('above the general reference');
  });
  it('sin traza ni avisos no dice nada', () => {
    expect(scenarioWarningLines(null)).toEqual([]);
    expect(scenarioWarningLines({})).toEqual([]);
    expect(scenarioWarningLines({ scenario_set: { scenarios: [{ name: 'a' }] } })).toEqual([]);
  });
});

describe('DCF reconciliation on the producer wire contract', () => {
  const display = { official_fair_value: 137.14, base_value: 120, scenario_range: [80, 190], currency: 'USD', share_basis: 'adr' };
  const wire = { engine: 'standard_dcf', official_fair_value: 120, scenario_range: [60, 170], display };
  it('reads only converted, verified display fields, not raw numbers or old range shapes', () => {
    expect(dcfReconciliationView(wire)).toEqual({ official: 137.14, currency: 'USD', shareBasis: 'adr', range: [80,190], baseRelation: 'different', verifiedBase: null, weights: null });
  });
  it('rejects partial, missing or ambiguous valuation units and other engines', () => {
    for (const data of [null, {}, { ...wire, display: null }, { ...wire, engine: 'shareholder_irr' },
      ...[null, 0, -1, '137.14', NaN].map(value => ({ ...wire, display: { ...display, official_fair_value: value } })),
      { ...wire, display: { ...display, currency: null } }, { ...wire, display: { ...display, share_basis: null } }]) {
      expect(dcfReconciliationView(data)).toBeNull();
    }
  });
  it('suppresses incomplete, reversed and method-shaped ranges', () => {
    for (const bad of [null, [100], [200,100], [0,100], [50,Infinity], { low: 80, high: 190 }]) {
      expect(dcfReconciliationView({ ...wire, display: { ...display, scenario_range: bad } })?.range).toBeNull();
    }
  });
});
