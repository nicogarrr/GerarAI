import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { DataDepthPanel } from '@/components/research/DataDepthPanel';
import { FairValueCard } from '@/components/research/FairValueCard';
import { MarginTrendPanel } from '@/components/research/MarginTrendPanel';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import {
  assessDataCompleteness,
  assessFairValueCoherence,
  assessMarginRisk,
} from '@/lib/research/model-coherence';
import type { MarginPoint, MarginTrendResponse } from '@/lib/research/margin-trend';

const NOW = new Date('2026-12-15T12:00:00Z');
const base: CanonicalFairValue = {
  value: 200, source: 'motor', label: 'Motor', publishable: true,
  as_of: '2026-12-14', thesis_version: null, stale: false, rule: null,
  reason: null, currency: 'USD', scenario_range: { low: 150, high: 260 },
};

describe('coherencia de modelos: cifra canónica o discrepancia declarada', () => {
  it('confianza alta solo si publicable, vigente y sin penalizaciones', () => {
    const c = assessFairValueCoherence(base, NOW);
    expect(c.confidence).toBe('high');
    expect(c.delay).toBe('recent');
    expect(c.ageDays).toBe(1);
    expect(c.rangeWidthPct).toBeCloseTo(55);
    expect(c.discrepancy).toBe(false);
  });

  it('declara la discrepancia cuando la cifra cae fuera de su rango (caso NVDA)', () => {
    const c = assessFairValueCoherence(
      { ...base, value: 320, estimated_inputs: ['wacc'], warnings: ['x'] }, NOW);
    expect(c.discrepancy).toBe(true);
    expect(c.reasons).toContain('value-outside-range');
    expect(c.confidence).toBe('limited');
    render(<FairValueCard reading={{ ...base, value: 320 }} ticker="NVDA" />);
    expect(screen.getByTestId('fair-value-discrepancy')).toHaveTextContent(/Discrepancia declarada/);
    expect(screen.getByTestId('fair-value-coherence')).toHaveTextContent(/Confianza:/);
  });

  it('retraso y orientativo bajan la confianza con motivo, sin % inventado', () => {
    const c = assessFairValueCoherence(
      { ...base, publishable: false, stale: true, as_of: '2026-06-01' }, NOW);
    expect(c.delay).toBe('old');
    expect(c.confidence).toBe('limited');
    expect(c.reasons).toEqual(expect.arrayContaining(['indicative', 'stale', 'lagging']));
  });

  it('sin cifra no hay confianza que pintar', () => {
    expect(assessFairValueCoherence({ ...base, value: null }, NOW).confidence).toBe('none');
  });
});

describe('completitud explicada', () => {
  const data = {
    ticker: 'DEMO',
    financials: { status: 'ok' as const, note: '', fiscal_years: 5, first_fiscal_year: 2021, last_fiscal_year: 2025 },
    prices: { status: 'ok' as const, note: '', days: 100, first_date: '2026-01-01', last_date: '2026-12-10' },
    transcripts: { status: 'n/d' as const, note: '', count: 0 },
  };
  it('score = bloques presentes/medidos y nombra el hueco y el retraso', () => {
    const c = assessDataCompleteness(data, NOW);
    expect(c).toMatchObject({ present: 2, total: 3, pct: 67, missing: ['transcripts'], priceAgeDays: 5 });
    render(<DataDepthPanel data={data} />);
    const el = screen.getByTestId('data-completeness');
    expect(el).toHaveTextContent('2 de 3');
    expect(el).toHaveTextContent(/Falta: transcripciones/);
    expect(el).toHaveTextContent(/hace 5 días|Último precio/);
  });
});

function point(pct: number | null, change: number | null): MarginPoint {
  return {
    label: 'x', pct, prior_pct: null, change_pp: change,
    status: pct === null ? 'SIN_DATOS' : 'DERIVADO',
    change_status: change === null ? 'SIN_DATOS' : 'DERIVADO', evidence: null,
  };
}
const margins = (g: number | null, o: number | null, n: number | null,
  gc: number | null = 0, nc: number | null = 0): MarginTrendResponse => ({
  ticker: 'DEMO', status: 'DERIVADO', as_of: '2026-03-01', unit: 'USD',
  unit_change: 'pp', note: '',
  series: [
    { date: '2024-12-31', prior_date: null, margins: {
      gross_margin: point(80, null), operating_margin: point(40, null), net_margin: point(30, null) } },
    { date: '2025-12-31', prior_date: '2024-12-31', margins: {
      gross_margin: point(g, gc), operating_margin: point(o, 0), net_margin: point(n, nc) } },
  ],
});

describe('riesgo de márgenes bruto/operativo/neto', () => {
  it('usa el último cierre y mide la brecha bruto→neto y operativo→neto', () => {
    const r = assessMarginRisk(margins(75, 30, 25));
    expect(r.closeDate).toBe('2025-12-31');
    expect(r.grossToNetPp).toBe(50);
    expect(r.operatingToNetPp).toBe(5);
    expect(r.level).toBe('medium');
    expect(r.reasons).toContain('gross-to-net-gap');
  });
  it('neto negativo con compresión es riesgo alto y se pinta sin scroll horizontal', () => {
    const { container } = render(<MarginTrendPanel data={margins(40, 5, -2, -3, -4)} />);
    expect(screen.getByTestId('margin-risk')).toHaveTextContent(/Riesgo de márgenes: alto/);
    expect(container.innerHTML).not.toContain('overflow-x-auto');
    expect(container.innerHTML).toContain('overflow-x-hidden');
  });
  it('sin márgenes no inventa nivel', () => {
    expect(assessMarginRisk({ ...margins(null, null, null), series: [] }).level).toBe('unknown');
  });
});
