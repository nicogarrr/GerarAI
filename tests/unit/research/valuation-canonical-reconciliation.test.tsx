import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import BlockedValuation from '@/components/research/BlockedValuation';
import { ShareholderIrrPanel } from '@/components/research/ShareholderIrrPanel';
import { ValuationCanonicalBanner } from '@/components/research/ValuationCanonicalBanner';
import type { ResearchValuation } from '@/lib/actions/research.actions';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import type { ShareholderIrrResponse } from '@/lib/research/shareholder-irr';
import { canonicalBannerNeeded, canonicalFairValueQuarantined, isUnassignedModel, valuationBlockerReasons } from '@/lib/research/valuation-display';

// Forma BRK.B (auditoría 17-dic-2026), cifras sintéticas: Resumen con valor
// justo/base/margen y Valoración bloqueada con TIR huérfana. Sin ticker real.
const canonical: CanonicalFairValue = {
  value: 238, base_value: 268, expected_value: 238,
  source: 'motor', label: 'Motor de valoración · valor esperado',
  publishable: true, as_of: '2026-12-16', thesis_version: null,
  stale: false, rule: 'motor_publicable', reason: null,
  currency: 'USD', share_basis: 'ordinary_share', publication_blockers: [],
};

describe('reconciliación canónica Resumen ↔ Valoración', () => {
  it('banner: misma cifra, base/esperado y margen que el Resumen, con explicación', () => {
    render(<ValuationCanonicalBanner canonical={canonical} price={400} priceCurrency="USD" />);
    const banner = screen.getByTestId('valuation-canonical-fair-value');
    expect(banner.textContent).toContain('238');
    expect(screen.getByTestId('valuation-canonical-base-expected').textContent).toContain('268');
    // Margen (238-400)/238 = -68,1 %, misma definición que el Resumen.
    expect(screen.getByTestId('valuation-canonical-margin').textContent).toContain('68,1');
    expect(banner.textContent).toContain('misma cifra canónica del Resumen');
  });

  it('banner orientativo: no oficial, sin margen y con bloqueos nombrados', () => {
    render(<ValuationCanonicalBanner
      canonical={{ ...canonical, publishable: false, source: 'motor_orientativo', publication_blockers: ['traceable_wacc'] }}
      price={496}
      priceCurrency="USD"
    />);
    expect(screen.getByTestId('valuation-canonical-indicative').textContent).toContain('no es el valor justo oficial');
    expect(screen.getByTestId('valuation-canonical-indicative').textContent).toContain('WACC sin cálculo trazable');
    expect(screen.queryByTestId('valuation-canonical-margin')).toBeNull();
  });

  it('banner en cuarentena: no pinta la cifra retenida en el Resumen', () => {
    const quarantined = { ...canonical, value: 2680, publishable: false, plausibility_warning: { ratio_to_price: 10 } };
    expect(canonicalFairValueQuarantined(quarantined)).toBe(true);
    render(<ValuationCanonicalBanner canonical={quarantined} price={496} priceCurrency="USD" />);
    expect(document.body.textContent).not.toContain('2.680');
    expect(document.body.textContent).toContain('Sin valor justo');
    expect(document.body.textContent).toContain('cuarentena');
  });

  it('sin canónica: ambas vistas sin cifra oficial, con el motivo', () => {
    render(<ValuationCanonicalBanner canonical={{ ...canonical, value: null, base_value: null, expected_value: null, publishable: false, reason: 'faltan net_debt' }} />);
    expect(document.body.textContent).toContain('Sin valor justo canónico');
    expect(document.body.textContent).toContain('faltan net_debt');
  });

  it('motivos: bloqueos e inputs del nivel superior y de la traza, sin repetir', () => {
    const reasons = valuationBlockerReasons({
      publication_blockers: ['traceable_wacc'],
      missing_inputs: ['net_debt'],
      trace: {
        publication_blockers: ['traceable_wacc', 'consenso_sin_conciliar'],
        missing_inputs: ['net_debt', 'shares_diluted'],
        scenario_notes: { expected: 'esperado N/D' },
      },
    });
    expect(reasons.blockers).toEqual(['traceable_wacc', 'consenso_sin_conciliar']);
    expect(reasons.missingInputs).toEqual(['net_debt', 'shares_diluted']);
    expect(reasons.notes).toEqual(['esperado N/D']);
  });

  it('BlockedValuation nombra los bloqueos aunque missing_inputs venga vacío', () => {
    const valuation: ResearchValuation = {
      ticker: 'SYN', model_type: 'insurer', status: 'insufficient_data',
      current_price: null, bear_value: null, base_value: null, bull_value: null,
      expected_value: null, margin_of_safety: null, reverse_dcf: {}, sensitivity: {},
      publication_blockers: ['traceable_wacc'],
      trace: { scenario_notes: { expected: 'esperado N/D por equity negativo' } },
    };
    render(<BlockedValuation valuation={valuation} ticker="SYN" />);
    expect(document.body.textContent).toContain('WACC sin cálculo trazable');
    expect(document.body.textContent).toContain('esperado N/D');
    expect(document.body.textContent).not.toContain('no especifica las entradas');
  });
});

describe('ShareholderIrrPanel: TIR y ponderado sin huérfanos', () => {
  const irrData: ShareholderIrrResponse = {
    status: 'ok', ticker: 'SYN',
    weighted_value_per_share: 50,
    value_per_share: { bear: 20, base: 50, bull: 80 },
    probabilities: { choice: 'uniforme', values: { bear: 1 / 3, base: 1 / 3, bull: 1 / 3 } },
    base_irr_10: 0.209, discount_rate: 0.1,
    starting_point: { currency: 'USD', share_basis: 'ordinary_share' },
    sensitivity: { years: 5, growths: [0.05], multiples: [10], irr: [[0.209]] },
  };

  it('sin entrada/terminal: ni TIR base ni sensibilidad huérfanas', () => {
    render(<ShareholderIrrPanel data={irrData} canonicalFairValue={{ value: null, publishable: false, reason: 'motor bloqueado' }} />);
    expect(screen.getByTestId('irr-basis').textContent).not.toContain('20,90');
    expect(screen.getByTestId('irr-sensitivity-no-basis')).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('20,90');
    expect(screen.getByTestId('irr-canonical-blocked').textContent).toContain('no es el valor justo oficial');
    expect(screen.getByTestId('irr-canonical-blocked').textContent).toContain('motor bloqueado');
  });

  it('ponderado que no cuadra con escenarios×probabilidades: N/D, no oficial', () => {
    render(<ShareholderIrrPanel data={{ ...irrData, weighted_value_per_share: 160.54, sensitivity: undefined }} />);
    expect(screen.getByTestId('irr-weighted-unverified')).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('160,54');
  });

  it('canónica orientativa o caducada: no reconcilia como oficial que manda', () => {
    // Forma del residual: valoración bloqueada con cifra orientativa y
    // TIR con entrada/terminal. La orientativa no puede salir a la vez
    // como «sin canónica publicable» y como «valor justo canónico ...
    // manda el canónico» frente al ponderado TIR.
    const withBasis: ShareholderIrrResponse = {
      ...irrData,
      starting_point: { price: 100, currency: 'USD', share_basis: 'ordinary_share' },
      scenarios: { base: { horizons: { '10': { exit_price: 663.4, irr: 0.209 } } } },
    };
    const { unmount } = render(<ShareholderIrrPanel
      data={withBasis}
      canonicalFairValue={{ value: 268, currency: 'USD', share_basis: 'ordinary_share', publishable: false, reason: 'motor bloqueado' }}
    />);
    expect(screen.getByTestId('irr-canonical-blocked').textContent).toContain('no es el valor justo oficial');
    expect(screen.queryByTestId('irr-cross-engine-reconciliation')).toBeNull();
    expect(document.body.textContent).not.toContain('manda el canónico');
    expect(document.body.textContent).not.toContain('268');
    // La TIR con base visible sigue como lectura de este motor.
    expect(screen.getByTestId('irr-basis').textContent).toContain('20,90');
    unmount();
    render(<ShareholderIrrPanel
      data={withBasis}
      canonicalFairValue={{ value: 268, currency: 'USD', share_basis: 'ordinary_share', publishable: true, stale: true }}
    />);
    expect(screen.queryByTestId('irr-cross-engine-reconciliation')).toBeNull();
    expect(document.body.textContent).not.toContain('manda el canónico');
  });

  it('con entrada/terminal la sensibilidad sí se pinta', () => {
    render(<ShareholderIrrPanel data={{
      ...irrData,
      starting_point: { price: 100, currency: 'USD', share_basis: 'ordinary_share' },
      scenarios: { base: { horizons: { '10': { exit_price: 663.4, irr: 0.209 } } } },
    }} />);
    expect(screen.queryByTestId('irr-sensitivity-no-basis')).toBeNull();
    expect(document.body.textContent).toContain('Sensibilidad de la TIR');
  });
});


describe('banner canónico también con motor publicable o sin modelo', () => {
  it('escenarios N/D (sin unidades verificadas): la canónica se reconcilia', () => {
    expect(canonicalBannerNeeded({ canonical, scenarioBase: null, scenarioExpected: null })).toBe(true);
  });

  it('base del motor distinta de la canónica del Resumen: se reconcilia', () => {
    expect(canonicalBannerNeeded({ canonical, scenarioBase: 300, scenarioExpected: 238 })).toBe(true);
    expect(canonicalBannerNeeded({ canonical, scenarioBase: 268, scenarioExpected: 260 })).toBe(true);
  });

  it('misma corrida del motor (base y esperado canónicos): sin banner duplicado', () => {
    expect(canonicalBannerNeeded({ canonical, scenarioBase: 268, scenarioExpected: 238 })).toBe(false);
  });

  it('cifra de la tesis con la misma base: se nombra la fuente', () => {
    expect(canonicalBannerNeeded({
      canonical: { ...canonical, source: 'tesis' }, scenarioBase: 268, scenarioExpected: 238,
    })).toBe(true);
  });

  it('sin cifra canónica no hay banner que reconciliar', () => {
    expect(canonicalBannerNeeded({
      canonical: { ...canonical, value: null }, scenarioBase: null, scenarioExpected: null,
    })).toBe(false);
    expect(canonicalBannerNeeded({ canonical: null, scenarioBase: null, scenarioExpected: null })).toBe(false);
  });

  it('«sin asignar» no se pinta como modelo en el bloqueo', () => {
    expect(isUnassignedModel('unassigned')).toBe(true);
    expect(isUnassignedModel('')).toBe(true);
    expect(isUnassignedModel('insurer')).toBe(false);
    const valuation: ResearchValuation = {
      ticker: 'SYN', model_type: 'unassigned', status: 'insufficient_data',
      current_price: null, bear_value: null, base_value: null, bull_value: null,
      expected_value: null, margin_of_safety: null, reverse_dcf: {}, sensitivity: {},
      missing_inputs: ['net_debt'], trace: {},
    };
    render(<BlockedValuation valuation={valuation} ticker="SYN" />);
    expect(document.body.textContent).toContain('Valoración bloqueada');
    expect(document.body.textContent).not.toContain('sin asignar');
  });
});
