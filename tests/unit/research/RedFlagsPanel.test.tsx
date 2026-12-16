import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { RedFlagsPanel } from '@/components/research/RedFlagsPanel';
import type { RedFlag, RedFlagsResponse } from '@/lib/research/red-flags';

function flag(key: string, label: string, status: RedFlag['status']): RedFlag {
  return {
    key, label, status, value: null, threshold: null, formula: 'A / B',
    inputs: {}, missing_inputs: [], detail: null,
  };
}

function fixture(): RedFlagsResponse {
  return {
    ticker: 'DEMO',
    summary: { total: 5, alertas: 2, sin_datos: 1, no_aplica: 1 },
    flags: [
      flag('stock', 'Inventarios', 'no_aplica'),
      { ...flag('backing', 'Respaldo de caja', 'ok'), value: 1.4 },
      { ...flag('debt', 'Deuda sobre caja', 'sin_datos'), missing_inputs: ['total_debt'] },
      {
        ...flag('accruals', 'Devengos', 'alerta'),
        value: 0.15, threshold: 0.1, detail: 'Revisar el flujo de caja.',
        inputs: {
          net_income: { value: 1234, source: 'SEC', fiscal_year: 2025, filed: '2026-01-20' },
          total_assets: { value: 0, source: 'SEC', fiscal_year: 2025, filed: 'sin-fecha' },
        },
      },
      flag('growth', 'Crecimiento', 'alerta'),
    ],
  };
}

describe('Red flags contables', () => {
  it('pone primero las alertas y los huecos sin mutar ni reclasificar la respuesta', () => {
    const data = fixture();
    const order = data.flags.map((f) => f.key);
    render(<RedFlagsPanel data={data} />);
    expect(screen.getAllByRole('heading', { level: 3 }).map((el) => el.textContent))
      .toEqual(['Devengos', 'Crecimiento', 'Deuda sobre caja', 'Respaldo de caja', 'Inventarios']);
    expect(data.flags.map((f) => f.key)).toEqual(order);
    expect(screen.getAllByText('Alerta')).toHaveLength(2);
    expect(screen.getByText('Alerta: 2')).toBeVisible();
    expect(screen.getByText('Sin datos: 1')).toBeVisible();
    expect(screen.getByText('No aplica: 1')).toBeVisible();
    expect(screen.getByText(/Faltan datos de: Deuda total/)).toBeVisible();
    expect(screen.getByText('No aplica')).toBeVisible();
  });

  it('mantiene visible la decisión y despliega solo el cálculo y sus fuentes', () => {
    render(<RedFlagsPanel data={fixture()} />);
    const card = within(screen.getByRole('heading', { name: 'Devengos' }).closest('li')!);
    expect(card.getByText('Revisar el flujo de caja.')).toBeVisible();
    expect(card.getByText(/Valor: 0,15 · Umbral: 0,1/)).toBeVisible();
    const formula = card.getByText('A / B');
    expect(formula).not.toBeVisible();
    const summary = card.getByText(/Fórmula · Fuentes/);
    expect(summary).toHaveTextContent('Fórmula · Fuentes: Devengos');
    fireEvent.click(summary);
    expect(formula).toBeVisible();
    expect(card.getByText(/Beneficio neto · FY2025 · 1.234 · SEC.*20 ene 2026/)).toBeVisible();
    expect(card.getByText(/Activos totales · FY2025 · 0 · SEC/)).not.toHaveTextContent('null');
    fireEvent.click(summary);
    expect(formula).not.toBeVisible();
  });

  it('sin fuentes no ofrece enlaces vacíos; mantiene estados y números en inglés', () => {
    render(<RedFlagsPanel data={fixture()} locale="en" />);
    expect(screen.getByText('No data')).toBeVisible();
    expect(screen.getByText('Not applicable')).toBeVisible();
    expect(screen.getByText(/Missing inputs: Total debt/)).toBeVisible();
    expect(screen.getByText(/Value: 0.15 · Threshold: 0.1/)).toBeVisible();
    const card = within(screen.getByRole('heading', { name: 'Deuda sobre caja' }).closest('li')!);
    expect(card.getByText('Formula')).toHaveTextContent('Formula: Deuda sobre caja');
    expect(card.queryByRole('link')).toBeNull();
  });

  it('sin datos no inventa alertas ni denota cobertura', () => {
    render(<RedFlagsPanel data={null} />);
    expect(screen.getByText(/Sin red flags calculables/)).toBeVisible();
    expect(screen.queryByRole('list')).toBeNull();
  });

  it('la advertencia sectorial es visible sin abrir la fórmula', () => {
    const data = fixture();
    data.sector_model = {
      key: 'bank', complete: false, missing_core_metrics: ['CET1'],
      note: 'Falta CET1. El análisis del banco no está completo.',
    };
    render(<RedFlagsPanel data={data} />);
    expect(screen.getByText(data.sector_model.note!)).toBeVisible();
    expect(screen.getAllByText('A / B').every((el) => el.closest('details')?.open === false)).toBe(true);
  });

  it.each([
    ['cet1_ratio', 0.1049, 0.105, '10,49 %', '10,5 %', 'alerta'],
    ['nonperforming_loan_ratio', 0.008, 0.05, '0,8 %', '5 %', 'ok'],
    ['nonperforming_loan_ratio', 0.050001, 0.05, '5,0001 %', '5 %', 'alerta'],
    ['return_on_tangible_equity', -0.003, 0, '-0,3 %', '0 %', 'alerta'],
    ['net_interest_margin', 0, 0, '0 %', '0 %', 'alerta'],
    ['net_interest_margin', null, 0, 'N/D', '0 %', 'sin_datos'],
    ['efficiency_ratio', 1.6, 0.65, '160 %', '65 %', 'alerta'],
    ['efficiency_ratio', 0.6500000001, 0.65, '> 65 %', '65 %', 'alerta'],
    ['return_on_tangible_equity', -0.0000000001, 0, '< 0 %', '0 %', 'alerta'],
  ] as const)('expresa %s en porcentaje sin ocultar el cruce del umbral (%s)', (key, value, threshold, shown, limit, status) => {
    const data = fixture();
    data.flags = [{ ...flag(key, 'Banco', status), value, threshold }];
    render(<RedFlagsPanel data={data} />);
    expect(screen.getByText(`Valor: ${shown} · Umbral: ${limit}`)).toBeVisible();
  });

  it('localiza las tasas en inglés y conserva la escala original de cada fuente, no solo el valor calculado', () => {
    const data = fixture();
    data.flags = [
      {
        ...flag('nonperforming_loan_ratio', 'NPL', 'ok'), value: 0.008, threshold: 0.05,
        inputs: { nonperforming_loan_ratio: { value: 0.008, source: 'SEC', fiscal_year: 2025, filed: null } },
      },
      {
        ...flag('return_on_tangible_equity', 'ROE', 'ok'), value: 0.125, threshold: 0,
        inputs: { net_income: { value: 1234, source: 'SEC', fiscal_year: 2025, filed: null } },
      },
      { ...flag('net_interest_margin', 'NIM', 'sin_datos'), threshold: 0 },
    ];
    render(<RedFlagsPanel data={data} locale="en" />);
    expect(screen.getByText('Value: 0.8% · Threshold: 5%')).toBeVisible();
    expect(screen.getByText('Value: 12.5% · Threshold: 0%')).toBeVisible();
    expect(screen.getByText('Value: N/A · Threshold: 0%')).toBeVisible();
    for (const summary of screen.getAllByText(/Formula · Sources/)) fireEvent.click(summary);
    expect(screen.getByText(/FY2025 · 0\.008 · SEC/)).toBeVisible();
    expect(screen.getByText(/FY2025 · 1,234 · SEC/)).toBeVisible();
  });
});
