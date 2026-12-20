import { healthMissingLabel } from '@/lib/research/missing-reason';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import ValuationSummaryGrid, { ValuationSummaryCard, clearValuationSummaryCache, openQuotes } from '@/components/research/ValuationSummaryGrid';
import { baseRateReach, baseRateText, safetyMargin, type ValuationSummary } from '@/lib/research/valuation-summary';

// El grid pide su route handler GET con window.fetch (antes server action
// EN SERIE, medido en prod 8-dic-2026); aquí se mockea fetch con el
// contrato {data, error} de la ruta. La tarjeta se prueba sin red.
const fetchMock = vi.fn();
const okBody = (data: unknown) => ({ ok: true, json: async () => ({ data, error: null }) });
beforeEach(() => {
  clearValuationSummaryCache();
  fetchMock.mockReset();
  fetchMock.mockResolvedValue(okBody({}));
  vi.stubGlobal('fetch', fetchMock);
});

export const item: ValuationSummary = {
  ticker: 'DEMO', fair_value: { value: 100, currency: 'USD', label: 'Motor de valoración', as_of: '2026-10-29', publishable: true, stale: false },
  reverse_dcf: { status: 'ok', required_revenue_growth: .08, as_of: '2026-10-29', source: 'Modelo fundamental persistido', market_price: 80, model_version_id: 1 },
  health: { status: 'not_evaluable', notice: 'Indicadores contables, no recomendación ni probabilidad de quiebra.', period_end: '2025-12-31',
    piotroski: { score: null, evaluated: 1, total: 9, methodology_url: 'https://example.com/piotroski', signals: [{ id: 'roa', label: 'Rentabilidad positiva', formula: 'NI / A > 0', point: 1, missing_input: null, evidence: [{ fact_id: 4, metric: 'net_income', value: 10, unit: 'USD', period_end: '2025-12-31', source_type: 'SEC', source_url: 'https://www.sec.gov/test' }] }] },
    altman: { score: null, status: 'not_evaluable', variant: 'Z_double_prime', reason: 'retained_earnings:FY2025', methodology_url: 'https://example.com/altman' } },
};
const quote = { symbol: 'DEMO', price: 80, currency: 'USD' };

describe('shared valuation', () => {
  it('keeps each model warning visible beside fair value, without changing value or margin', () => {
    const warnings = ['P/B cap applied.', 'NAV floored to zero.'];
    const { unmount } = render(<ValuationSummaryCard item={{ ...item, fair_value: { ...item.fair_value, warnings } }} quote={quote} />);
    const list = screen.getByTestId('fair-value-warnings');
    expect(list.closest('dd')?.parentElement).toHaveTextContent('100');
    for (const warning of warnings) expect(screen.getByText(warning)).toBeVisible();
    expect(safetyMargin(80, 'USD', { ...item.fair_value, warnings })).toBeCloseTo(.2);
    unmount();
    render(<ValuationSummaryCard item={item} quote={quote} />);
    expect(screen.queryByTestId('fair-value-warnings')).toBeNull();
  });

  it('the ticker heading link is 44x44 (width included) at 375px', () => {
    // Auditoría 375px (30-nov-2026, prod): altura 44 pero anchura 25-37 px
    // en tickers cortos (BN 25,59 px). min-w-11 completa la caja.
    render(<ValuationSummaryCard item={item} quote={quote} />);
    expect(screen.getByRole('link', { name: 'DEMO' })).toHaveClass('min-h-11', 'min-w-11');
  });

  it('shows the cash-burn base rate beside the fair value, only when present', () => {
    const msg = 'Punto de partida: la empresa aún pierde dinero y quema caja.';
    const { unmount } = render(<ValuationSummaryCard item={{ ...item, base_rate: { message_es: msg, message_en: 'Starting point.' } }} quote={quote} />);
    expect(screen.getByText(msg)).toBeInTheDocument();
    unmount();
    render(<ValuationSummaryCard item={item} quote={quote} />);
    expect(screen.queryByText(msg)).toBeNull();
    expect(baseRateText({ message_es: 'es', message_en: 'en' }, 'en')).toBe('en');
    expect(baseRateText({ message_es: 'es' }, 'en')).toBe('es');
    expect(baseRateText(null, 'es')).toBeNull();
  });
  it('reverse DCF says how often comparable companies reached the required growth', () => {
    const formula = 'el precio exige +15.7%/año de ingresos durante 5 años (DCF inverso); menos del 5% …';
    const check = { share: 0.05, bound: '<', horizon_years: 5, n: 39, formula };
    const { unmount } = render(<ValuationSummaryCard item={{ ...item, reverse_dcf: { ...item.reverse_dcf, base_rate_check: check } }} quote={quote} />);
    // Alcance y fórmula viven tras la (i); la fórmula ya no es un
    // title hover-only dentro de la viñeta.
    expect(screen.queryByTestId('reverse-dcf-base-rate-reach')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Más información: DCF inverso/ }));
    const reach = screen.getByTestId('reverse-dcf-base-rate-reach');
    expect(reach.textContent).toMatch(/menos del 5\s?% de empresas comparables en 5 años/);
    expect(reach.getAttribute('title')).toBeNull();
    expect(screen.getByText(formula)).toBeInTheDocument();
    unmount();
    render(<ValuationSummaryCard item={{ ...item, reverse_dcf: { ...item.reverse_dcf, base_rate_check: { share: null } } }} quote={quote} />);
    expect(screen.queryByTestId('reverse-dcf-base-rate-reach')).toBeNull();
    expect(baseRateReach({ share: 0.4, bound: '=' })).toEqual({ key: 'reachEq', share: 0.4 });
    expect(baseRateReach({ share: 0.95, bound: '>' })?.key).toBe('reachGt');
    expect(baseRateReach(null)).toBeNull();
  });
  it('distinguishes discount-to-value from upside and rejects mismatches', () => {
    expect(safetyMargin(80, 'USD', item.fair_value)).toBeCloseTo(.2);
    expect(safetyMargin(120, 'USD', item.fair_value)).toBeCloseTo(-.2);
    for (const price of [null, 0, -1, NaN, Infinity]) expect(safetyMargin(price, 'USD', item.fair_value)).toBeNull();
    expect(safetyMargin(80, 'EUR', item.fair_value)).toBeNull();
    expect(safetyMargin(80, null, item.fair_value)).toBeNull();
    // Orientativo (no publicable): la cifra se enseña etiquetada, pero
    // sin margen derivado (auditoría 15-dic-2026: márgenes muy negativos
    // junto a «Valoración no publicable» se leían como decisión).
    expect(safetyMargin(80, 'USD', { ...item.fair_value, publishable: false })).toBeNull();
    expect(safetyMargin(80, 'USD', { ...item.fair_value, value: NaN })).toBeNull();
  });
  it('the card states over/under fair value in plain language, from the same margin', () => {
    // A12-vivo: la tarjeta mostraba valor justo + etiqueta de método + % sin
    // decir si el precio está por encima o por debajo del valor intrínseco.
    const { unmount } = render(<ValuationSummaryCard item={item} quote={quote} />);
    const verdict = screen.getByTestId('valuation-verdict');
    expect(verdict.textContent).toMatch(/Infravalorado según el valor justo/);
    expect(verdict.textContent).toMatch(/20,0\s?%/);
    expect(verdict.textContent).toMatch(/80,00\sUS\$/);
    expect(verdict.textContent).toMatch(/100,00\sUS\$/);
    unmount();
    const second = render(<ValuationSummaryCard item={item} quote={{ ...quote, price: 120 }} />);
    expect(screen.getByTestId('valuation-verdict').textContent).toMatch(/Sobrevalorado según el valor justo/);
    second.unmount();
    // Valor orientativo: cifra etiquetada, sin veredicto ni margen.
    render(<ValuationSummaryCard item={{ ...item, fair_value: { ...item.fair_value, publishable: false, label: 'Motor de valoración (orientativo)' } }} quote={quote} />);
    expect(screen.queryByTestId('valuation-verdict')).toBeNull();
    expect(screen.getByTestId('valuation-margin').textContent).toMatch(/—/);
    expect(document.body.textContent).toMatch(/orientativo/i);
    expect(document.body.textContent).not.toContain('No evaluable');
  });
  it('cuarentena: extremo no publicable no pinta cifra en la tarjeta, sí el motivo', () => {
    render(<ValuationSummaryCard item={{ ...item, fair_value: { ...item.fair_value, value: 2700, publishable: false, label: 'Motor de valoración (orientativo)' } }} quote={quote} />);
    expect(document.body.textContent).not.toContain('2.700');
    expect(document.body.textContent).not.toContain('33,75');
    expect(screen.getByTestId('valuation-margin').textContent).toMatch(/—/);
    // Motivo visible sin abrir la (i): la cuarentena se lee en la tarjeta.
    expect(screen.getByTestId('valuation-fair-value-reason').textContent).toMatch(/cuarentena/);
  });
  it('extremo publicable: titular capado >5× como la fila, sin cifra ni múltiplo precisos', () => {
    render(<ValuationSummaryCard item={{ ...item, fair_value: { ...item.fair_value, value: 2700, publishable: true } }} quote={quote} />);
    expect(screen.getByTestId('valuation-fair-value-capped').textContent).toMatch(/>5×/);
    expect(screen.getByTestId('valuation-fair-value-sanity').textContent).toMatch(/>5×/);
    expect(document.body.textContent).not.toContain('33,8');
    // Ni la cifra precisa en el title del titular capado.
    expect(screen.getByTestId('valuation-fair-value-capped').getAttribute('title')).toBeNull();
    expect(document.body.innerHTML).not.toContain('2.700');
    expect(screen.getByTestId('valuation-margin').textContent).toMatch(/—/);
  });
  it('extremo publicable sin precio: el ratio de origen capa igual (watchlist)', () => {
    render(<ValuationSummaryCard item={item} quote={{ symbol: 'DEMO', price: null, currency: null, fairValue: { value: 2700, publishable: true, currency: 'USD', label: 'INFERIDO', asOf: null, reason: null, source: 'motor', ratio: 27 } }} />);
    expect(screen.getByTestId('valuation-fair-value-capped').textContent).toMatch(/>5×/);
    expect(document.body.textContent).not.toContain('27,0×');
  });
  it('compares London pence quotes in pounds, never GBp as GBP', () => {
    // Valor justo 15 £; cotización 1.200 GBp = 12 £ -> (15 - 12) / 15 = 20 %.
    const gbp = { ...item.fair_value, value: 15, currency: 'GBP' };
    expect(safetyMargin(1200, 'GBp', gbp)).toBeCloseTo(.2);
    expect(safetyMargin(1200, 'GBX', gbp)).toBeCloseTo(.2);
    expect(safetyMargin(12, 'GBP', gbp)).toBeCloseTo(.2);
    // Un valor justo rotulado en peniques no se compara a ciegas.
    expect(safetyMargin(12, 'GBP', { ...gbp, currency: 'GBp' })).toBeNull();
  });
  it('márgenes imposibles: fuera de banda y ≤0,5x hueco discreto con múltiplo, como la fila', () => {
    // AMD -779,5 % (valor 0,11x el precio) y PRM +96 % (27x): fuera de la
    // banda 0,2x-5x del motor, la tarjeta muestra «—» y el porqué tras la (i).
    expect(safetyMargin(879.5, 'USD', item.fair_value)).toBeNull();
    expect(safetyMargin(12, 'USD', { ...item.fair_value, value: 322 })).toBeNull();
    const amd = render(<ValuationSummaryCard item={item} quote={{ symbol: 'AMD', price: 879.5, currency: 'USD' }} />);
    expect(screen.getByTestId('valuation-margin').textContent).toMatch(/—/);
    expect(document.body.textContent).not.toContain('No evaluable');
    fireEvent.click(screen.getByRole('button', { name: /Más información: Valor justo/ }));
    expect(screen.getByText(/fuera de la banda 0,2x–5x/)).toBeInTheDocument();
    expect(screen.queryByTestId('valuation-verdict')).toBeNull();
    amd.unmount();
    // CRM -128 % (valor 0,44x el precio, dentro de banda 0,2x-5x): misma
    // regla que la fila de watchlist — sin margen ≤-100 %, con el múltiplo
    // «Revisar: 0,44×» y el motivo correcto tras la (i), no «fuera de banda».
    expect(safetyMargin(228, 'USD', item.fair_value)).toBeNull();
    expect(safetyMargin(200, 'USD', item.fair_value)).toBeNull();
    expect(safetyMargin(199, 'USD', item.fair_value)).toBeCloseTo(-0.99);
    const crm = render(<ValuationSummaryCard item={item} quote={{ symbol: 'CRM', price: 228, currency: 'USD' }} />);
    expect(screen.getByTestId('valuation-margin').textContent).toMatch(/—/);
    expect(screen.getByTestId('valuation-margin').textContent).not.toMatch(/128|-100/);
    expect(screen.getByTestId('valuation-fair-value-sanity').textContent).toMatch(/Revisar: 0,44×/);
    expect(screen.queryByTestId('valuation-verdict')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Más información: Valor justo/ }));
    expect(screen.getByText(/supera el doble del valor justo/)).toBeInTheDocument();
    expect(screen.queryByText(/fuera de la banda 0,2x–5x/)).toBeNull();
    crm.unmount();
    // 3x: margen visible y «Revisar» como en la tabla, no margen pelado.
    render(<ValuationSummaryCard item={{ ...item, fair_value: { ...item.fair_value, value: 300 } }} quote={{ symbol: 'DEMO', price: 100, currency: 'USD' }} />);
    expect(screen.getByTestId('valuation-fair-value-sanity').textContent).toMatch(/Revisar: 3,0×/);
  });
  it('sin margen por divisa distinta o caducado: motivo real, no «fuera de banda»', () => {
    const fx = render(<ValuationSummaryCard item={item} quote={{ symbol: 'DEMO', price: 80, currency: 'EUR' }} />);
    expect(screen.getByTestId('valuation-margin').textContent).toMatch(/—/);
    fireEvent.click(screen.getByRole('button', { name: /Más información: Valor justo/ }));
    expect(screen.getByText(/Sin cotización comparable/)).toBeInTheDocument();
    fx.unmount();
    render(<ValuationSummaryCard item={{ ...item, fair_value: { ...item.fair_value, stale: true } }} quote={quote} />);
    fireEvent.click(screen.getByRole('button', { name: /Más información: Valor justo/ }));
    expect(screen.getByText(/valor justo está caducado/)).toBeInTheDocument();
  });
  it('veredicto en Londres: peniques convertidos a libras, no 1.200 £', () => {
    render(<ValuationSummaryCard item={{ ...item, fair_value: { ...item.fair_value, value: 15, currency: 'GBP' } }} quote={{ symbol: 'DEMO.L', price: 1200, currency: 'GBp' }} />);
    const verdict = screen.getByTestId('valuation-verdict');
    expect(verdict.textContent).toMatch(/12,00\sGBP/);
    expect(verdict.textContent).not.toMatch(/1\.200/);
  });
  it('renders sourced points, dated model, partial not scored as zero', () => {
    render(<ValuationSummaryCard item={item} quote={quote} />);
    expect(screen.getByText('— (1/9 puntos con datos)')).toBeInTheDocument();
    expect(screen.getByText((text) => /^20[,.]0?0?\s*%$/.test(text))).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Beneficio neto: 10\s?US\$/ })).toHaveAttribute('href', 'https://www.sec.gov/test');
    expect(screen.getByText(/precio de mercado usado/)).toBeInTheDocument();
  });
  it('evidence rows never name the provider; quality warning stays (Nico order, #5747 reverted)', () => {
    // #5747 reintrodujo sourceDisplay visible en las dos ramas (con y sin
    // enlace). La retirada global de etiquetas de fuente (31-oct) lo prohíbe:
    // la procedencia vive en la pestaña Fuentes, el aviso de calidad se queda.
    const copy = structuredClone(item);
    copy.health.piotroski.signals[0].evidence = [
      { fact_id: 4, metric: 'net_income', value: 10, unit: 'USD', period_end: '2025-12-31', source_type: 'sec', source_url: 'https://www.sec.gov/test' },
      { fact_id: 5, metric: 'total_assets', value: 20, unit: 'USD', period_end: '2025-12-31', source_type: 'yahoo_fundamentals', source_url: 'http://untrusted' },
    ];
    render(<ValuationSummaryCard item={copy} quote={quote} />);
    // Rama con enlace: ni «SEC EDGAR» ni el id en crudo como texto visible.
    const linked = screen.getByRole('link', { name: /Beneficio neto: 10\s?US\$/ });
    expect(linked).toHaveAttribute('href', 'https://www.sec.gov/test');
    expect(linked.textContent).not.toMatch(/SEC/);
    // Rama sin enlace: aviso de no oficial presente, proveedor ausente.
    const warning = screen.getByText(/Incluye cifras no oficiales/);
    const row = warning.closest('li') as HTMLElement;
    expect(row.textContent).toMatch(/Activos totales: 20\s?US\$/);
    expect(row.textContent).not.toMatch(/Yahoo/);
    expect(screen.queryByText(/SEC EDGAR|Yahoo Finance/)).toBeNull();
  });
  it('renders unavailable values and full scores without false certainty', () => {
    const copy = structuredClone(item);
    copy.fair_value.value = null;
    copy.fair_value.stale = true;
    copy.reverse_dcf = { ...copy.reverse_dcf, status: 'not_evaluable', as_of: null };
    copy.health.piotroski.score = 7;
    copy.health.piotroski.signals[0].point = null;
    copy.health.piotroski.signals[0].missing_input = 'total_assets';
    copy.health.piotroski.signals[0].evidence[0].source_url = 'http://untrusted';
    copy.health.altman.score = 2.5;
    copy.health.reason = 'Datos incompletos';
    render(<ValuationSummaryCard item={copy} quote={quote} />);
    expect(screen.getByText('7/9')).toBeInTheDocument();
    expect(screen.getByText('Datos incompletos')).toBeInTheDocument();
  });
  it('renders a flagged partial Piotroski and the reasons behind each discreet gap', () => {
    const copy = structuredClone(item);
    copy.fair_value = { ...copy.fair_value, value: null, publishable: false, label: 'Sin valor justo', reason: 'La última valoración del motor no dio cifra: faltan net_debt.' };
    copy.reverse_dcf = { ...copy.reverse_dcf, status: 'not_evaluable', required_revenue_growth: null, as_of: null, reason: 'El precio de mercado queda fuera de todo escenario que el modelo puede valorar con el margen FCF actual; hace falta un método acorde al tipo de empresa.' };
    copy.health.status = 'partial';
    copy.health.piotroski.score = 6;
    copy.health.piotroski.evaluated = 7;
    copy.health.piotroski.partial = true;
    render(<ValuationSummaryCard item={copy} quote={quote} />);
    expect(screen.getByText('6/9 · 7/9 criterios evaluados')).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('No evaluable');
    expect(screen.queryByText(/queda fuera de todo escenario/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Más información: Valor justo/ }));
    expect(screen.getByText(/no dio cifra/)).toBeInTheDocument();
    expect(screen.getByText(/Supuestos pendientes de inferir/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Más información: DCF inverso/ }));
    expect(screen.getByText(/queda fuera de todo escenario/)).toBeInTheDocument();
  });
  it('loads a batch and does not show old symbols after a change', async () => {
    fetchMock.mockResolvedValue(okBody({ DEMO: item }));
    const view = render(<ValuationSummaryGrid quotes={[quote]} />);
    await waitFor(() => expect(screen.getByRole('link', { name: 'DEMO' })).toBeInTheDocument());
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/valuation-summaries?symbols=DEMO');
    fetchMock.mockResolvedValue(okBody({}));
    view.rerender(<ValuationSummaryGrid quotes={[{ ...quote, symbol: 'OTHER' }]} />);
    await waitFor(() => expect(screen.getByText(/Sin empresas/)).toBeInTheDocument());
    expect(screen.queryByRole('link', { name: 'DEMO' })).not.toBeInTheDocument();
  });
  it('handles network failure and empty lists', async () => {
    fetchMock.mockRejectedValue(new Error('down'));
    const view = render(<ValuationSummaryGrid quotes={[quote]} />);
    await waitFor(() => expect(screen.getByText(/no está disponible ahora/)).toBeInTheDocument());
    view.rerender(<ValuationSummaryGrid quotes={[]} />);
    expect(view.container).toBeEmptyDOMElement();
  });
  it('a degraded 200 {data:{}, error} asks for retry, never shows an empty list', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ data: {}, error: 'upstream_failed' }) });
    render(<ValuationSummaryGrid quotes={[quote]} />);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reintentar' })).toBeInTheDocument());
    expect(screen.queryByText(/Sin empresas/)).not.toBeInTheDocument();
  });
  it('Piotroski en llano y Altman con zona y contexto preingresos (ASTS)', () => {
    const copy = structuredClone(item);
    copy.health.context = 'early_revenue';
    copy.health.piotroski.score = 2;
    copy.health.piotroski.evaluated = 9;
    copy.health.altman.score = 0.1;
    copy.health.altman.context = 'early_revenue';
    render(<ValuationSummaryCard item={copy} quote={quote} />);
    expect(screen.getByText('2/9')).toBeInTheDocument();
    expect(screen.getByText(/Nueve comprobaciones de salud contable/)).toBeInTheDocument();
    expect(screen.getByTestId('health-early-revenue-context')).toHaveTextContent(/sin ingresos relevantes/);
    expect(screen.getByTestId('altman-early-revenue-context')).toHaveTextContent(/no como una probabilidad de quiebra/);
    expect(screen.getByText(/zona de riesgo según las referencias del autor/)).toBeInTheDocument();
    // El punto de cada señal se lee en texto, no como un 1/0 pelado.
    expect(screen.getByText(/Rentabilidad positiva: 1 punto/)).toBeInTheDocument();
  });
  it('names missing inputs and evidence in Spanish, not backend keys', () => {
    const copy = structuredClone(item);
    copy.health.piotroski.signals[0].point = null;
    copy.health.piotroski.signals[0].missing_input = 'total_assets:FY2024';
    render(<ValuationSummaryCard item={copy} quote={quote} />);
    expect(screen.getByText('Dato pendiente: Activos totales (ejercicio 2024)')).toBeInTheDocument();
    expect(screen.getByText('Dato pendiente: Beneficios retenidos (ejercicio 2025)')).toBeInTheDocument();
    expect(screen.queryByText(/total_assets|retained_earnings|net_income/)).not.toBeInTheDocument();
  });
  it('explains the safety-margin formula once per section, not per card', async () => {
    const other: ValuationSummary = { ...item, ticker: 'OTRO' };
    fetchMock.mockResolvedValue(okBody({ DEMO: item, OTRO: other }));
    render(<ValuationSummaryGrid quotes={[quote, { ...quote, symbol: 'OTRO' }]} />);
    await waitFor(() => expect(screen.getByRole('link', { name: 'OTRO' })).toBeInTheDocument());
    // La lista va codificada en un solo parámetro (sin encodeURIComponent el
    // mutante pediría '?symbols=DEMO,OTRO' en crudo).
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/valuation-summaries?symbols=DEMO%2COTRO');
    // Ruido fuera: la fórmula no se pinta sobre las tarjetas; tras la
    // (i) aparece una sola vez por sección, no por tarjeta.
    expect(screen.queryByText(/Solo misma divisa y valor entre 0,2x y 5x/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Más información: Valoración y salud financiera/ }));
    expect(screen.getAllByText(/Solo misma divisa y valor entre 0,2x y 5x/)).toHaveLength(1);
  });
  it('explains margin vs reverse DCF once per section, not per card', async () => {
    const other: ValuationSummary = { ...item, ticker: 'OTRO' };
    fetchMock.mockResolvedValue(okBody({ DEMO: item, OTRO: other }));
    render(<ValuationSummaryGrid quotes={[quote, { ...quote, symbol: 'OTRO' }]} />);
    await waitFor(() => expect(screen.getByRole('link', { name: 'OTRO' })).toBeInTheDocument());
    // El precio del DCF inverso es el de mercado usado, no una valoración;
    // la reconciliación se pinta una sola vez por sección, como el margen,
    // y el precio reetiquetado va una vez por tarjeta (dato de cada empresa).
    expect(screen.queryByText(/Son preguntas distintas/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Más información: Valoración y salud financiera/ }));
    expect(screen.getAllByText(/Son preguntas distintas/)).toHaveLength(1);
    expect(screen.getAllByText(/precio de mercado usado/)).toHaveLength(3);
  });
  it('the card itself no longer repeats the formula and keeps the Altman Z double-prime label', () => {
    render(<ValuationSummaryCard item={item} quote={quote} />);
    expect(screen.queryByText(/Solo misma divisa y valor entre 0,2x y 5x/)).toBeNull();
    // Z'' (doble prima) es una variante real documentada en el backend
    // (data-engine/app/services/financial_health.py): la etiqueta se queda.
    expect(screen.getByText(/Altman Z''/)).toBeInTheDocument();
  });
  it('healthMissingLabel keeps already-written reasons', () => {
    expect(healthMissingLabel('current_liabilities:FY2023')).toBe('Pasivo corriente (ejercicio 2023)');
    expect(healthMissingLabel('long_term_debt')).toBe('Deuda a largo plazo');
    expect(healthMissingLabel('periodos no comparables')).toBe('periodos no comparables');
    expect(healthMissingLabel('denominador no positivo')).toBe('denominador no positivo');
  });
});

describe('valuation summary tap targets (mobile ≥44 px)', () => {
  it('ticker link, methodology links and the details toggle are 44 px tall', () => {
    render(<ValuationSummaryCard item={item} quote={quote} />);
    const targets = [
      screen.getByRole('link', { name: 'DEMO' }),
      screen.getByRole('link', { name: 'Método Piotroski' }),
      screen.getByRole('link', { name: 'Método Altman' }),
      screen.getByText(/Ver puntos, fuentes/),
    ];
    for (const el of targets) expect(el.className).toMatch(/min-h-(11|\[44px\])/);
  });
});

describe('ValuationSummaryGrid: carga y error visibles con reintento', () => {
  it('mientras carga pinta spinner con role=status; un fallo ofrece Reintentar y vuelve a pedir', async () => {
    const { fireEvent } = await import('@testing-library/react');
    fetchMock.mockReset();
    fetchMock.mockRejectedValueOnce(new Error('boom')).mockImplementationOnce(() => new Promise(() => {}));
    const { container } = render(<ValuationSummaryGrid quotes={[quote]} />);
    expect(screen.getByRole('status')).toHaveAttribute('aria-busy', 'true');
    expect(container.querySelector('svg.animate-spin')).not.toBeNull();
    const retry = await screen.findByRole('button', { name: 'Reintentar' });
    expect(retry.className).toContain('min-h-11');
    fireEvent.click(retry);
    expect(screen.getByRole('status')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('cabeceras ok pero cuerpo que nunca termina: error con reintento, no spinner eterno', async () => {
    vi.useFakeTimers();
    try {
      const { act } = await import('@testing-library/react');
      fetchMock.mockReset();
      fetchMock.mockImplementation(async () => ({ ok: true, json: () => new Promise(() => {}) }));
      render(<ValuationSummaryGrid quotes={[quote]} />);
      expect(screen.getByRole('status')).toBeVisible();
      await act(async () => { await vi.advanceTimersByTimeAsync(30_001); });
      expect(screen.queryByRole('status')).toBeNull();
      expect(screen.getByRole('button', { name: 'Reintentar' })).toBeVisible();
    } finally {
      vi.useRealTimers();
    }
  });

  it('una petición que no responde pasa a error tras el tiempo máximo, no se queda cargando', async () => {
    vi.useFakeTimers();
    try {
      const { act } = await import('@testing-library/react');
      fetchMock.mockReset();
      fetchMock.mockImplementation(() => new Promise(() => {}));
      render(<ValuationSummaryGrid quotes={[quote]} />);
      expect(screen.getByRole('status')).toBeVisible();
      await act(async () => { await vi.advanceTimersByTimeAsync(30_001); });
      expect(screen.queryByRole('status')).toBeNull();
      expect(screen.getByRole('button', { name: 'Reintentar' })).toBeVisible();
    } finally {
      vi.useRealTimers();
    }
  });
});


describe('ValuationSummaryGrid: lotes progresivos y caché (screener)', () => {
  const many = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF', 'GGG'].map(symbol => ({ symbol, price: 80, currency: 'USD' }));
  it('pinta las tarjetas del primer lote sin esperar al resto', async () => {
    let releaseSecond!: (v: unknown) => void;
    fetchMock.mockImplementation((url: string) => url.includes('GGG')
      ? new Promise(resolve => { releaseSecond = resolve; })
      : Promise.resolve(okBody({ AAA: { ...item, ticker: 'AAA' } })));
    render(<ValuationSummaryGrid quotes={many} />);
    // Primer lote (6 símbolos) ya visible mientras el segundo sigue en vuelo:
    // antes un solo lote de 25 dejaba la sección en «Cargando…» hasta el final.
    await waitFor(() => expect(screen.getByRole('link', { name: 'AAA' })).toBeInTheDocument());
    expect(screen.getByRole('status')).toBeVisible();
    expect(fetchMock.mock.calls.map(c => c[0])).toContain('/api/valuation-summaries?symbols=AAA%2CBBB%2CCCC%2CDDD%2CEEE%2CFFF');
    releaseSecond(okBody({ GGG: { ...item, ticker: 'GGG' } }));
    await waitFor(() => expect(screen.getByRole('link', { name: 'GGG' })).toBeInTheDocument());
    expect(screen.queryByRole('status')).toBeNull();
  });
  it('reutiliza la caché por símbolo al volver a montar (sin nueva petición)', async () => {
    fetchMock.mockResolvedValue(okBody({ DEMO: item }));
    const first = render(<ValuationSummaryGrid quotes={[quote]} />);
    await waitFor(() => expect(screen.getByRole('link', { name: 'DEMO' })).toBeInTheDocument());
    first.unmount();
    render(<ValuationSummaryGrid quotes={[quote]} />);
    expect(screen.getByRole('link', { name: 'DEMO' })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
  it('un lote fallido no tira los demás y Reintentar solo repite ese lote', async () => {
    fetchMock.mockImplementation((url: string) => url.includes('GGG')
      ? Promise.reject(new Error('down'))
      : Promise.resolve(okBody({ AAA: { ...item, ticker: 'AAA' } })));
    render(<ValuationSummaryGrid quotes={many} />);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reintentar' })).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'AAA' })).toBeInTheDocument();
    fetchMock.mockResolvedValue(okBody({ GGG: { ...item, ticker: 'GGG' } }));
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
    await waitFor(() => expect(screen.getByRole('link', { name: 'GGG' })).toBeInTheDocument());
    // 2 lotes iniciales + 1 reintento solo del fallido (GGG), no del lote bueno.
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[2]?.[0]).toBe('/api/valuation-summaries?symbols=GGG');
  });
});

describe('valor justo por ticker de Cartera (14-dic-2026)', () => {
  // ASTS/RKLB/ONDS/KRKNF con valor orientativo del motor; BN/UBER
  // publicables. Margen solo si publicable; el orientativo enseña la
  // cifra etiquetada sin porcentaje derivado ni «No evaluable».
  const cases = [
    { ticker: 'ASTS', price: 80, fair: 100, publishable: false },
    { ticker: 'RKLB', price: 50, fair: 40, publishable: false },
    { ticker: 'ONDS', price: 10, fair: 12, publishable: false },
    { ticker: 'KRKNF', price: 20, fair: 25, publishable: false },
    { ticker: 'BN', price: 85, fair: 100, publishable: true },
    { ticker: 'BABA', price: 150, fair: 180, publishable: true },
  ];
  it.each(cases)('$ticker muestra valor justo; margen solo si publicable', ({ ticker, price, fair, publishable }) => {
    const copy = structuredClone(item);
    copy.ticker = ticker;
    copy.fair_value = { ...copy.fair_value, value: fair, publishable, label: publishable ? 'Motor de valoración' : 'Motor de valoración (orientativo)' };
    render(<ValuationSummaryCard item={copy} quote={{ symbol: ticker, price, currency: 'USD' }} />);
    if (publishable) expect(screen.getByTestId('valuation-margin').textContent).toMatch(/%/);
    else expect(screen.getByTestId('valuation-margin').textContent).toMatch(/—/);
    expect(document.body.textContent).not.toContain('No evaluable');
    expect(document.body.textContent).not.toContain('N/D');
  });
  it('BABA con 0 acciones queda fuera de las tarjetas de Cartera', () => {
    expect(openQuotes([
      { symbol: 'BABA', price: 150, currency: 'USD', quantity: 0 },
      { symbol: 'ASTS', price: 80, currency: 'USD', quantity: 10 },
      { symbol: 'BN', price: 85, currency: 'USD' },
    ]).map((q) => q.symbol)).toEqual(['ASTS', 'BN']);
  });
});
