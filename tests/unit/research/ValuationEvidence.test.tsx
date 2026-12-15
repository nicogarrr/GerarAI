import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ValuationEvidence } from '@/components/research/ValuationEvidence';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import { LocaleProvider } from '@/lib/i18n/client';

const trace = {
  scenarios: { base: { definition: { assumptions: { fcf_margin: 0.12, revenue_growth: 0.07 } } } },
  periods: { fcf_margin: 'FY2025' },
  wacc: 0.095,
  wacc_source: 'calculated_metric',
  scenario_set: {
    scenarios: [
      { name: 'ALTO', warnings: [{ id: 'growth_outside_reference', value: 0.58, reference_low: 0, reference_high: 0.2 }] },
      { name: 'BASE', warnings: [{ id: 'margin_above_reference', value: 0.12, reference: 0.1 }] },
    ],
  },
};

describe('ValuationEvidence', () => {
  it.each(['principiante', 'intermedio', 'avanzado'] as const)('mantiene visibles avisos y origen del WACC al plegar o abrir en %s', (mode) => {
    render(
      <ExperienceModeProvider mode={mode}>
        <ValuationEvidence trace={trace} locale="es">
          <p>Detalle del DCF inverso</p>
        </ValuationEvidence>
      </ExperienceModeProvider>,
    );
    const detail = screen.getByText('Detalle del DCF inverso');
    const toggle = screen.getByText('Metodología y límites');
    const check = () => {
      const inputs = screen.getByText(/Supuestos del escenario base/);
      expect(inputs).toBeVisible();
      expect(inputs).toHaveTextContent(/margen FCF.*FY2025.*crecimiento de ingresos.*WACC 9,50.*calculado con insumos trazables/);
      expect(screen.getAllByRole('listitem')).toHaveLength(2);
      expect(screen.getByText(/ALTO.*fuera de la referencia/)).toBeVisible();
      expect(screen.getByText(/BASE.*por encima de la referencia/)).toBeVisible();
    };
    expect(detail.closest('details')?.open).toBe(mode === 'avanzado');
    check();
    fireEvent.click(toggle);
    expect(detail.closest('details')?.open).toBe(mode !== 'avanzado');
    check();
  });

  it('distinguishes a default, untraceable rate from a sourced estimate in English', () => {
    render(
      <LocaleProvider locale="en">
        <ValuationEvidence trace={{ ...trace, wacc_source: 'tag_default' }} locale="en">
          <p>Method</p>
        </ValuationEvidence>
      </LocaleProvider>,
    );
    expect(screen.getByText(/Base scenario assumptions/)).toHaveTextContent(/WACC 9\.50.*without a traceable source/);
    expect(screen.queryByText(/calculated from traceable inputs/)).not.toBeInTheDocument();
    expect(screen.getByText(/ALTO.*outside the general reference/)).toBeVisible();
  });

  it('sin origen declarado no atribuye uno, pero conserva la cifra y no crea avisos', () => {
    render(<ValuationEvidence trace={{ wacc: 0.095 }} locale="es"><p>Detalle</p></ValuationEvidence>);
    expect(screen.getByText(/Supuestos del escenario base/)).toHaveTextContent(/^Supuestos del escenario base: WACC 9,50 %\.$/);
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
  });

  it('conserva los avisos sin inventar supuestos ni fuentes cuando falta la cifra', () => {
    render(
      <ValuationEvidence trace={{ scenario_set: trace.scenario_set, wacc_source: 'calculated_metric' }} locale="es">
        <p>Detalle</p>
      </ValuationEvidence>,
    );
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
    expect(screen.queryByText(/WACC|Supuestos del escenario base|trazables/)).not.toBeInTheDocument();
  });

  it('sin traza solo muestra el desplegable, sin filas vacías', () => {
    render(<ValuationEvidence trace={null} locale="es"><p>Detalle</p></ValuationEvidence>);
    expect(screen.getByText('Metodología y límites')).toBeVisible();
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
    expect(screen.queryByText(/WACC|Supuestos del escenario base/)).not.toBeInTheDocument();
  });
});
