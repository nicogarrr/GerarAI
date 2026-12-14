import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ValuationSummaryCard } from '@/components/research/ValuationSummaryGrid';
import { LocaleProvider } from '@/lib/i18n/client';
import { reverseBaseRateMissing, type ValuationSummary } from '@/lib/research/valuation-summary';

const item: ValuationSummary = {
  ticker: 'DEMO', fair_value: { value: 100, currency: 'USD', label: 'Motor de valoración', as_of: '2026-10-29', publishable: true, stale: false },
  reverse_dcf: { status: 'ok', required_revenue_growth: .08, as_of: '2026-10-29', source: 'Modelo fundamental persistido', market_price: 80, model_version_id: 1 },
  health: { status: 'not_evaluable', notice: 'Indicadores contables, no recomendación ni probabilidad de quiebra.', period_end: '2025-12-31',
    piotroski: { score: null, evaluated: 0, total: 9, methodology_url: 'https://example.com/piotroski', signals: [] },
    altman: { score: null, status: 'not_evaluable', variant: 'Z_double_prime', methodology_url: 'https://example.com/altman' } },
};
const quote = { symbol: 'DEMO', price: 80, currency: 'USD' };
const HORIZON = 'la tasa base mide plazos de 1, 2, 3, 5, 7 y 10 años y el DCF inverso usa 8: no se compara un plazo distinto';

// La tasa vive en la ayuda del DCF, no en la tarjeta cerrada. Comprobar
// ausencias antes de abrirla también pasaría si el botón dejase de funcionar.
async function openDcfHelp(name = 'Más información: DCF inverso: crecimiento exigido') {
  const button = screen.getByRole('button', { name });
  expect(button).toHaveAttribute('aria-expanded', 'false');
  button.focus();
  fireEvent.click(button);
  const dialog = await screen.findByRole('dialog', { name });
  expect(dialog).toBeVisible();
  expect(button).toHaveAttribute('aria-expanded', 'true');
  expect(button).toHaveAttribute('aria-controls', dialog.id);
  expect(button).toHaveFocus();
  return { button, dialog };
}

/**
 * #5381 (r5-valor) añadió en el backend el motivo del N/D de la tasa base del
 * DCF inverso ({share: null, reason}), pero la tarjeta solo pintaba la cifra:
 * con share null no salía NADA y el lector no sabía si faltaba o no aplicaba.
 */
describe('DCF inverso: tasa base N/D con su motivo', () => {
  it('con share null explica el N/D y permite cerrar con Escape sin perder el foco', async () => {
    render(<ValuationSummaryCard item={{ ...item, reverse_dcf: { ...item.reverse_dcf, base_rate_check: { share: null, horizon_years: 8, reason: HORIZON } } }} quote={quote} />);
    const { button, dialog } = await openDcfHelp();
    const nd = within(dialog).getByTestId('reverse-dcf-base-rate-missing');
    expect(nd).toBeVisible();
    expect(nd).toHaveTextContent(`Tasa base N/D: ${HORIZON}`);
    expect(within(dialog).queryByTestId('reverse-dcf-base-rate-reach')).toBeNull();
    fireEvent.keyDown(button, { key: 'Escape' });
    await waitFor(() => expect(dialog).not.toBeInTheDocument());
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button).toHaveFocus();
  });

  it('el motivo de divisa sin tipo oficial también se ve', async () => {
    const reason = 'sin tipo de cambio oficial TWD/USD: los tramos de tamaño de la tasa base están en dólares';
    render(<ValuationSummaryCard item={{ ...item, reverse_dcf: { ...item.reverse_dcf, base_rate_check: { share: null, reason } } }} quote={quote} />);
    const { dialog } = await openDcfHelp();
    const nd = within(dialog).getByTestId('reverse-dcf-base-rate-missing');
    expect(nd).toBeVisible();
    expect(nd).toHaveTextContent(reason);
  });

  it('sin cifra ni motivo no inventa la tasa ni su causa', async () => {
    render(<ValuationSummaryCard item={{ ...item, reverse_dcf: { ...item.reverse_dcf, base_rate_check: { share: null } } }} quote={quote} />);
    const { dialog } = await openDcfHelp();
    expect(dialog).toHaveTextContent('no es una previsión');
    expect(within(dialog).queryByTestId('reverse-dcf-base-rate-missing')).toBeNull();
    expect(within(dialog).queryByTestId('reverse-dcf-base-rate-reach')).toBeNull();
  });

  it('si falta el DCF muestra su motivo y no el de la tasa base', async () => {
    render(<ValuationSummaryCard item={{ ...item, reverse_dcf: { ...item.reverse_dcf, status: 'insufficient_data', required_revenue_growth: null, reason: 'Sin modelo', base_rate_check: { share: null, reason: HORIZON } } }} quote={quote} />);
    const { dialog } = await openDcfHelp();
    expect(dialog).toHaveTextContent('Sin modelo');
    expect(dialog).not.toHaveTextContent(HORIZON);
    expect(within(dialog).queryByTestId('reverse-dcf-base-rate-missing')).toBeNull();
  });

  it('si hay tasa conserva la cifra, el horizonte y la fuente del dato', async () => {
    render(<ValuationSummaryCard item={{ ...item, reverse_dcf: { ...item.reverse_dcf, base_rate_check: { share: 0.2, bound: '=', horizon_years: 5, reason: null } } }} quote={quote} />);
    const { dialog } = await openDcfHelp();
    expect(within(dialog).queryByTestId('reverse-dcf-base-rate-missing')).toBeNull();
    const reach = within(dialog).getByTestId('reverse-dcf-base-rate-reach');
    expect(reach).toBeVisible();
    expect(reach).toHaveTextContent(/20\s*% de empresas comparables en 5 años.*tasa base SEC/);
  });

  it('la ayuda en inglés también permite leer el motivo traducido', async () => {
    render(
      <LocaleProvider locale="en">
        <ValuationSummaryCard item={{ ...item, reverse_dcf: { ...item.reverse_dcf, base_rate_check: { share: null, horizon_years: 8, reason: HORIZON } } }} quote={quote} />
      </LocaleProvider>,
    );
    const { dialog } = await openDcfHelp('More information: Reverse DCF: required growth');
    const nd = within(dialog).getByTestId('reverse-dcf-base-rate-missing');
    expect(nd).toBeVisible();
    expect(nd).toHaveTextContent(/Base rate N\/A:.*reverse DCF uses 8: a different horizon is not compared/);
  });

  it('en inglés el motivo de plazo se traduce; los demás se dejan tal cual', () => {
    expect(reverseBaseRateMissing({ share: null, reason: HORIZON }, 'en')).toBe('the base rate measures horizons of 1, 2, 3, 5, 7 and 10 years and the reverse DCF uses 8: a different horizon is not compared');
    expect(reverseBaseRateMissing({ share: null, reason: HORIZON }, 'es')).toBe(HORIZON);
    expect(reverseBaseRateMissing({ share: 0.1, reason: HORIZON }, 'es')).toBeNull();
    expect(reverseBaseRateMissing(null, 'es')).toBeNull();
  });
});
