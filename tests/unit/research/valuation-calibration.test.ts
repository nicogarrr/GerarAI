import { describe, expect, it } from 'vitest';

import {
  crossEngineReconciliation,
  dcfReverseAgreement,
  fairValueBand,
  ratioOutsideBand,
} from '@/lib/research/valuation-calibration';

describe('fairValueBand (banda canónica 0,2x–5x)', () => {
  it('extremos de la auditoría quedan fuera de banda, sin señal', () => {
    expect(fairValueBand(12.5)).toBe('extreme');
    expect(fairValueBand(0.08)).toBe('extreme');
    expect(ratioOutsideBand(12.5)).toBe(true);
    expect(ratioOutsideBand(0.08)).toBe(true);
  });

  it('bordes exactos de la banda son publicables; 2x/0,5x es revisar', () => {
    expect(fairValueBand(5)).toBe('review');
    expect(fairValueBand(0.2)).toBe('review');
    expect(fairValueBand(2)).toBe('review');
    expect(fairValueBand(0.5)).toBe('review');
    expect(fairValueBand(1.25)).toBe('ok');
    expect(fairValueBand(0.8)).toBe('ok');
  });

  it('sin ratio comparable no se inventa banda', () => {
    expect(fairValueBand(null)).toBe('unknown');
    expect(fairValueBand(undefined)).toBe('unknown');
    expect(fairValueBand(Number.NaN)).toBe('unknown');
    expect(fairValueBand(0)).toBe('unknown');
    expect(ratioOutsideBand(null)).toBe(false);
  });
});

describe('dcfReverseAgreement (DCF ↔ DCF inverso)', () => {
  it('acuerdo barato: valor base sobre el precio y exigido bajo la base', () => {
    const a = dcfReverseAgreement({ baseValue: 130, price: 100, requiredGrowth: 0.04, baseGrowth: 0.09 });
    expect(a.state).toBe('aligned');
    expect(a.direction).toBe('cheap');
    expect(a.confidence).toBe('normal');
  });

  it('acuerdo caro: valor base bajo el precio y exigido sobre la base', () => {
    const a = dcfReverseAgreement({ baseValue: 70, price: 100, requiredGrowth: 0.18, baseGrowth: 0.09 });
    expect(a.state).toBe('aligned');
    expect(a.direction).toBe('expensive');
    expect(a.confidence).toBe('normal');
  });

  it('conclusiones opuestas: conflicto declarado y confianza baja', () => {
    // DCF dice barato (+30 %) pero el precio exige crecer más que la base:
    // no son los mismos inputs; no se elige una conclusión en silencio.
    const cheapButDemanding = dcfReverseAgreement({ baseValue: 130, price: 100, requiredGrowth: 0.16, baseGrowth: 0.09 });
    expect(cheapButDemanding.state).toBe('conflict');
    expect(cheapButDemanding.direction).toBeNull();
    expect(cheapButDemanding.confidence).toBe('low');
    const expensiveButUndemanding = dcfReverseAgreement({ baseValue: 70, price: 100, requiredGrowth: 0.02, baseGrowth: 0.09 });
    expect(expensiveButUndemanding.state).toBe('conflict');
    expect(expensiveButUndemanding.confidence).toBe('low');
  });

  it('zonas muertas: en línea sin señal en ninguno de los dos', () => {
    const a = dcfReverseAgreement({ baseValue: 100.3, price: 100, requiredGrowth: 0.092, baseGrowth: 0.09 });
    expect(a.state).toBe('in_line');
    expect(a.direction).toBeNull();
  });

  it('una sola señal fuera de la zona muerta es parcial, no acuerdo pleno', () => {
    const a = dcfReverseAgreement({ baseValue: 130, price: 100, requiredGrowth: 0.092, baseGrowth: 0.09 });
    expect(a.state).toBe('partial');
    expect(a.direction).toBe('cheap');
  });

  it('sin datos comparables no hay reconciliación inventada', () => {
    expect(dcfReverseAgreement({ baseValue: null, price: 100, requiredGrowth: 0.1, baseGrowth: 0.09 }).state).toBe('unknown');
    expect(dcfReverseAgreement({ baseValue: 130, price: 0, requiredGrowth: 0.1, baseGrowth: 0.09 }).state).toBe('unknown');
    expect(dcfReverseAgreement({ baseValue: 130, price: 100, requiredGrowth: null, baseGrowth: 0.09 }).confidence).toBeNull();
  });
});

describe('crossEngineReconciliation (TIR ↔ valor justo canónico)', () => {
  it('mega-cap rentable con motores opuestos: conflicto declarado, no promedio', () => {
    // Forma UBER auditoría 15-dic: ponderado TIR ~50 frente a canónico ~160.
    const r = crossEngineReconciliation({ canonicalValue: 160.54, secondaryValue: 50 });
    expect(r.state).toBe('conflict');
    expect(r.confidence).toBe('low');
    expect(r.ratio).toBeCloseTo(0.311, 3);
    expect(r.gap).toBeCloseTo(-0.689, 3);
  });

  it('mega-cap madura con motores en la misma zona: acuerdo', () => {
    // Forma Microsoft: ambos motores a <25 % de distancia.
    expect(crossEngineReconciliation({ canonicalValue: 500, secondaryValue: 460 }).state).toBe('aligned');
    expect(crossEngineReconciliation({ canonicalValue: 500, secondaryValue: 625 }).state).toBe('aligned');
  });

  it('europea ESEF: brecha intermedia es revisar; otra divisa no se compara', () => {
    expect(crossEngineReconciliation({ canonicalValue: 40, secondaryValue: 60 }).state).toBe('review');
    expect(crossEngineReconciliation({ canonicalValue: 40, secondaryValue: 60, sameCurrencyAndBasis: false }).state).toBe('unknown');
  });

  it('pre-revenue sin ponderado publicable: sin reconciliación inventada', () => {
    // Forma ASTS/pre-revenue: el motor TIR no publica ponderado (null/negativo).
    expect(crossEngineReconciliation({ canonicalValue: 80, secondaryValue: null }).state).toBe('unknown');
    expect(crossEngineReconciliation({ canonicalValue: 80, secondaryValue: -12 }).state).toBe('unknown');
    expect(crossEngineReconciliation({ canonicalValue: null, secondaryValue: 50 }).confidence).toBeNull();
  });

  it('bordes 0,5x/2x son revisar, fuera es conflicto', () => {
    expect(crossEngineReconciliation({ canonicalValue: 100, secondaryValue: 50 }).state).toBe('review');
    expect(crossEngineReconciliation({ canonicalValue: 100, secondaryValue: 200 }).state).toBe('review');
    expect(crossEngineReconciliation({ canonicalValue: 100, secondaryValue: 201 }).state).toBe('conflict');
    expect(crossEngineReconciliation({ canonicalValue: 100, secondaryValue: 49 }).state).toBe('conflict');
  });
});
