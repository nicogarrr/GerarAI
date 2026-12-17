/** Renderiza la página /taxes de verdad (mocks solo en los bordes de datos). */
import { AppError, AuthenticationError } from '@/lib/types/errors';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en', assistant: null as unknown, thresholds: {} as unknown, holdings: [] as unknown, report: {} as unknown, refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: h.refresh }) }));

vi.mock('@/lib/i18n/server', async () => {
  const { createTranslator } = await import('@/lib/i18n/translate');
  const { createFormatters } = await import('@/lib/format');
  return { getT: async () => createTranslator(h.locale), getFormat: async () => createFormatters(h.locale) };
});
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn: vi.fn() }));
vi.mock('@/components/taxes/TaxesView', async () => {
  // Keep the actual threshold card, mock the rest of the view.
  const { Modelo720Section } = await import('@/components/taxes/FilingSections');
  return { default: ({ initialReport, initialThresholds720, initialThresholds720Unavailable }: {
    initialReport: Record<string, unknown> | null; initialThresholds720: Record<string, unknown> | null; initialThresholds720Unavailable: boolean;
  }) => (
    <div data-testid="taxes-view" data-report-state={initialReport?.state ?? undefined}>
      <Modelo720Section thresholds={initialThresholds720} file720={null} unavailable={initialThresholds720Unavailable} />
    </div>
  ) };
});
vi.mock('@/lib/actions/taxes.actions', () => ({
  getTaxHoldings: async () => { if (h.holdings instanceof Error) throw h.holdings; return h.holdings; },
  getTaxReport: async () => { if (h.report instanceof Error) throw h.report; return h.report; },
  getModelo720Thresholds: async () => {
    if (h.thresholds instanceof Error) throw h.thresholds;
    return h.thresholds;
  },
  getModelo720File: async () => ({}),
  getTaxAssistant: async () => {
    if (h.assistant instanceof Error) throw h.assistant;
    return h.assistant;
  },
}));

import { LocaleProvider } from '@/lib/i18n/client';
import TaxesPage from '@/app/(root)/taxes/page';

async function renderPage() {
  const ui = await TaxesPage({ searchParams: Promise.resolve({ year: '2025' }) });
  render(<LocaleProvider locale={h.locale}>{ui}</LocaleProvider>);
}

beforeEach(() => {
  h.locale = 'es';
  h.thresholds = {};
  h.holdings = [];
  h.report = {};
  h.refresh.mockClear();
  h.assistant = { fiscal_year: 2025, overall: 'ok', disclaimer: 'd', steps: [{ id: 'datos', status: 'ok', code: 'datos.ok', detail: 'DETALLE_BACKEND' }], review_queue: [{ source: 'ventas', kind: 'over_sell', ticker: 'AAA', reason: 'r' }] };
});

describe('pagina /taxes', () => {
  it.each([['es', 'Ejercicio 2025'], ['en', 'Tax year 2025']] as const)('acceso al ejercicio desde la cabecera (%s)', async (locale, name) => {
    h.locale = locale;
    await renderPage();
    expect(screen.getByRole('link', { name })).toHaveAttribute('href', '#tax-year');
  });

  it('muestra aviso fiscal, asistente y vista, en ese orden', async () => {
    await renderPage();
    const notice = screen.getByTestId('fiscal-notice');
    const assistant = screen.getByTestId('tax-assistant');
    const view = screen.getByTestId('taxes-view');
    expect(notice.compareDocumentPosition(assistant) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(assistant.compareDocumentPosition(view) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(assistant.textContent).toContain('Asistente de la renta');
    // los datos del asistente llegan a la pagina (paso, detalle traducido y cola)
    expect(assistant.querySelector('[data-step="datos"]')).not.toBeNull();
    expect(assistant.textContent).toContain('Hay operaciones, dividendos o intereses del ejercicio.');
    expect(assistant.textContent).not.toContain('DETALLE_BACKEND');
    expect(assistant.querySelector('[data-source="ventas"]')?.textContent).toContain('AAA');
    // El aviso legal ya no es bloque amarillo: vive tras la (i) del titulo.
    expect(notice.textContent).not.toContain('asesoramiento fiscal');
    fireEvent.click(screen.getByRole('button', { name: /Orientativo, no es asesoramiento fiscal/ }));
    expect(document.body.textContent).toContain('no es asesoramiento fiscal');
  });

  it('en ingles el aviso dice "not tax advice" y el asistente esta traducido', async () => {
    h.locale = 'en';
    await renderPage();
    expect(screen.getByTestId('fiscal-notice').textContent).not.toMatch(/not tax advice/);
    fireEvent.click(screen.getByRole('button', { name: /not tax advice/ }));
    expect(document.body.textContent).toMatch(/not tax advice/);
    const text = screen.getByTestId('tax-assistant').textContent ?? '';
    expect(text).toContain('Tax return assistant');
    expect(text).toContain('The year has trades, dividends or interest.');
    expect(text).toContain('You sell more than you bought');
    expect(text).not.toContain('Hay operaciones');
  });

  it.each([
    ['es', ['1 ene 2025', '31 mar 2025', '4 abr 2025', '30 jun 2025', '29 dic 2025', '25 jun 2025', '5 nov 2025', '1 mar 2025']],
    ['en', ['Jan 1, 2025', 'Mar 31, 2025', 'Apr 4, 2025', 'Jun 30, 2025', 'Dec 29, 2025', 'Jun 25, 2025', 'Nov 5, 2025', 'Mar 1, 2025']],
  ] as const)('localiza las fechas de dia civil del asistente, calendario y cola (%s)', async (locale, dates) => {
    h.locale = locale;
    h.assistant = {
      ...(h.assistant as object),
      guide_720: { status: 'atencion', filing_window: { from: '2025-01-01', to: '2025-03-31' } },
      calendar: { milestones: [{ id: 'campana_renta', status: 'en_curso', starts_on: '2025-04-04', ends_on: '2025-06-30',
        sell_by: '2025-12-29', domiciliacion_hasta: '2025-06-25', segundo_plazo: '2025-11-05' }] },
      review_queue: [{ source: 'ventas', kind: 'over_sell', ticker: 'AAA', date: '2025-03-01', currency: 'USD', reason: 'r' }],
    };
    await renderPage();
    const [from, to, starts, ends, sell, debit, second, review] = dates;
    expect.soft(screen.getByTestId('guide-720').textContent).toContain(from);
    expect.soft(screen.getByTestId('guide-720').textContent).toContain(to);
    for (const date of [starts, ends, sell, debit, second]) {
      expect.soft(screen.getByTestId('tax-calendar').textContent).toContain(date);
    }
    expect.soft(screen.getByTestId('review-queue').textContent).toContain(`AAA · ${review} · USD`);
    expect.soft(screen.getByTestId('tax-assistant').textContent).not.toMatch(/2025-\d{2}-\d{2}/);
  });

  it('no inventa ni desplaza fechas fiscales ausentes o inválidas', async () => {
    h.assistant = {
      ...(h.assistant as object),
      guide_720: { status: 'atencion', filing_window: { from: '2025-02-30', to: '2025-03-31' } },
      calendar: { milestones: [
        { id: 'modelo_720', status: 'en_curso', starts_on: '2025-02-30', ends_on: '2025-03-31', sell_by: 'no-date' },
        { id: 'campana_renta', status: 'sin_fecha_oficial', starts_on: null, ends_on: null },
      ] },
      review_queue: [{ source: 'ventas', kind: 'over_sell', ticker: 'AAA', date: '2025-02-30', currency: 'USD', reason: 'r' }],
    };
    await renderPage();
    expect(screen.getByTestId('guide-720').textContent).not.toContain('Plazo: del');
    const calendar = screen.getByTestId('tax-calendar');
    expect(calendar.querySelector('[data-milestone="modelo_720"]')?.textContent).toContain('N/D');
    expect(calendar.querySelector('[data-milestone="campana_renta"]')?.textContent).toContain('Habitualmente');
    expect(screen.getByTestId('review-queue').textContent).toContain('AAA · USD');
    expect(screen.getByTestId('tax-assistant').textContent).not.toMatch(/2025-02-30|2 mar 2025|no-date/);
  });

  it.each([
    ['es', 'Plazo: del', 'Habitualmente', '29 feb 2024', 'N/D'],
    ['en', 'Filing window:', 'Usually', 'Feb 29, 2024', 'N/A'],
  ] as const)('rechaza fechas no canónicas sin perder el día bisiesto ni el hito sin fecha (%s)', async (locale, windowText, habitual, leapDay, notAvailable) => {
    h.locale = locale;
    h.assistant = {
      ...(h.assistant as object),
      guide_720: { status: 'atencion', filing_window: { from: '2025-2-30', to: '2025-03-31' } },
      calendar: { milestones: [
        { id: 'modelo_720', status: 'en_curso', starts_on: '2025-02-30T00:00:00Z', ends_on: '2025-03-31',
          sell_by: '2025', domiciliacion_hasta: '2025-06-25', segundo_plazo: '2025-11-05T23:00:00Z' },
        { id: 'campana_renta', status: 'sin_fecha_oficial', starts_on: null, ends_on: null },
      ] },
      review_queue: [
        { source: 'intereses', kind: 'manual_review', ticker: 'BAD1', date: '2025-2-30', currency: 'USD', reason: 'r' },
        { source: 'intereses', kind: 'manual_review', ticker: 'BAD2', date: '2025-02-30T00:00:00Z', currency: 'USD', reason: 'r' },
        { source: 'intereses', kind: 'manual_review', ticker: 'BAD3', date: '2025', currency: 'USD', reason: 'r' },
        { source: 'compras', kind: 'zero_cost_buys', ticker: 'GOOD', date: '2024-02-29', currency: 'USD', reason: 'r' },
      ],
    };
    await renderPage();
    expect.soft(screen.getByTestId('guide-720').textContent).not.toContain(windowText);
    const calendar = screen.getByTestId('tax-calendar');
    const badMilestone = calendar.querySelector('[data-milestone="modelo_720"]');
    expect.soft(badMilestone?.textContent).toContain(notAvailable);
    expect.soft(badMilestone?.textContent).not.toMatch(/2025|2026/);
    const undatedMilestone = calendar.querySelector('[data-milestone="campana_renta"]');
    expect.soft(undatedMilestone?.getAttribute('data-status')).toBe('sin_fecha_oficial');
    expect.soft(undatedMilestone?.textContent).toContain(habitual);
    const queue = screen.getByTestId('review-queue').textContent;
    for (const ticker of ['BAD1', 'BAD2', 'BAD3']) expect.soft(queue).toContain(`${ticker} · USD`);
    expect.soft(queue).toContain(`GOOD · ${leapDay} · USD`);
  });

  it('si el asistente falla, la pagina sigue con aviso y estado no disponible', async () => {
    h.assistant = new Error('boom');
    await renderPage();
    expect(screen.getByTestId('fiscal-notice')).toBeTruthy();
    expect(screen.getByTestId('tax-assistant').textContent).toContain('no está disponible');
    expect(screen.getByTestId('taxes-view')).toBeTruthy();
  });

  it('una sesion caducada en el asistente se propaga, no se pinta como no disponible', async () => {
    h.assistant = new AuthenticationError();
    await expect(TaxesPage({ searchParams: Promise.resolve({ year: '2025' }) })).rejects.toBeInstanceOf(AuthenticationError);
  });

  it.each(['holdings', 'report'] as const)('la lectura fiscal limitada (%s) no se vuelve un ejercicio vacío', async (source) => {
    h[source] = new AppError('stub', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 75 });
    await renderPage();
    expect(screen.getByRole('alert')).toHaveTextContent('Demasiadas peticiones');
    const retry = screen.getByRole('button', { name: /Reintentar en 75 s/ });
    expect(retry).toBeDisabled();
    fireEvent.click(retry);
    expect(h.refresh).not.toHaveBeenCalled();
    expect(screen.queryByTestId('taxes-view')).not.toBeInTheDocument();
  });

  it('si las dos lecturas limitan, usa la mayor espera enviada', async () => {
    h.holdings = new AppError('stub holdings', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 70 });
    h.report = new AppError('stub report', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 119 });
    await renderPage();
    expect(screen.getByRole('button', { name: /Reintentar en 119 s/ })).toBeDisabled();
  });

  it.each([400, 404])('un HTTP %i del informe no afirma que no se haya generado', async status => {
    const error = new AppError('stub', 'RESEARCH_API_ERROR', status);
    h.report = error;
    await expect(TaxesPage({ searchParams: Promise.resolve({ year: '2025' }) })).rejects.toBe(error);
  });

  it('el informe realmente no generado conserva su estado válido', async () => {
    h.report = { state: 'not_generated', persisted: false, summary: null };
    await renderPage();
    expect(screen.getByTestId('taxes-view')).toHaveAttribute('data-report-state', 'not_generated');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it.each([429, 404])('un error HTTP %i leyendo el 720 no equivale a un chequeo sin generar', async (status) => {
    h.thresholds = new AppError('stub', 'RESEARCH_API_ERROR', status);
    await renderPage();
    expect(screen.getByText(/El chequeo 720 no está disponible.*No significa que no te aplique/)).toBeInTheDocument();
    expect(screen.getByTestId('tax-assistant')).toBeInTheDocument();
  });

  it('una respuesta válida de cobertura desconocida conserva su categoría y no se pinta como caída', async () => {
    h.thresholds = { categories: { valores: { status: 'desconocido', total_base: null } } };
    await renderPage();
    expect(screen.getByText('N/D')).toBeInTheDocument();
    expect(screen.queryByText(/El chequeo 720 no está disponible/)).not.toBeInTheDocument();
  });
});
