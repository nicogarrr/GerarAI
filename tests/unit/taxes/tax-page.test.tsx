/** Renderiza la página /taxes de verdad (mocks solo en los bordes de datos). */
import { AppError, AuthenticationError } from '@/lib/types/errors';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en', assistant: null as unknown, thresholds: {} as unknown }));

vi.mock('@/lib/i18n/server', async () => {
  const { createTranslator } = await import('@/lib/i18n/translate');
  return { getT: async () => createTranslator(h.locale) };
});
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn: vi.fn() }));
vi.mock('@/components/taxes/TaxesView', async () => {
  // Keep the actual threshold card, mock the rest of the view.
  const { Modelo720Section } = await import('@/components/taxes/FilingSections');
  return { default: ({ initialThresholds720, initialThresholds720Unavailable }: {
    initialThresholds720: Record<string, unknown> | null; initialThresholds720Unavailable: boolean;
  }) => (
    <div data-testid="taxes-view">
      <Modelo720Section thresholds={initialThresholds720} file720={null} unavailable={initialThresholds720Unavailable} />
    </div>
  ) };
});
vi.mock('@/lib/actions/taxes.actions', () => ({
  getTaxHoldings: async () => [],
  getTaxReport: async () => ({}),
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

import TaxesPage from '@/app/(root)/taxes/page';

async function renderPage() {
  const ui = await TaxesPage({ searchParams: Promise.resolve({ year: '2025' }) });
  render(ui as React.ReactElement);
}

beforeEach(() => {
  h.locale = 'es';
  h.thresholds = {};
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
