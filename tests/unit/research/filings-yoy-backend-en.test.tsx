import { readFileSync } from 'node:fs';
import { render, screen } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: (name: string) => (name === 'gerarai_locale' ? { value: 'en' } : undefined) }), headers: async () => new Headers() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })) }));
const researchRequest = vi.fn();
vi.mock('@/lib/research/client', () => ({ researchRequest: (...args: unknown[]) => researchRequest(...args) }));

import FilingsYoyPage from '@/app/(root)/research/[ticker]/filings/page';
import { filingsYoyText } from '@/lib/research/filings-yoy-text';

// Frases que mandan filing_yoy_service.py y filing_changes.py en castellano
// (motivos, etiqueta del análisis y nombres de sección). Si cambian allí, este
// test avisa de que la tabla en inglés se ha quedado atrás.
const BACKEND: Array<[string, string]> = [
  ['data-engine/app/services/filing_yoy_service.py', 'Sin informe comparable del mismo periodo del año anterior.'],
  ['data-engine/app/services/filing_yoy_service.py', 'Análisis de texto aún no generado para este informe.'],
  ['data-engine/app/services/filing_changes.py', 'Sin texto identificable en uno o ambos informes.'],
  ['data-engine/app/services/filing_changes.py', 'Sección demasiado extensa para la comparación acotada.'],
  ['data-engine/app/services/filing_changes.py', 'Comparación textual, no materialidad financiera'],
  ['data-engine/app/services/filing_changes.py', 'Factores de riesgo'],
  ['data-engine/app/services/filing_changes.py', 'Perspectivas y guidance'],
  ['data-engine/app/services/filing_changes.py', 'Partes relacionadas'],
];
const SPANISH = /[áéíóúñ]|\b(sin|del|para|informe|año|sección|partes|factores)\b/i;

// filing_yoy_service.py: SEC_DOWNLOAD_UNAVAILABLE (causa de despliegue cuando
// el emisor tiene CIK y no hay documento oficial guardado).
const SEC_CAUSE = ' Este despliegue obtiene el texto de los filings de sec.gov y esa descarga no siempre esta disponible (p. ej., si la SEC bloquea el acceso), asi que el documento oficial puede no haberse guardado aun.';
const SEC_CAUSE_EN = ' This deployment obtains filing text from sec.gov and that download is not always available (e.g. if the SEC blocks access), so the official document may not have been stored yet.';

const side = (value: string) => ({ value, period: '2024', unit: 'USD', source: { url: 'https://www.sec.gov/x', published_at: null } });
const page = async () => render(await FilingsYoyPage({ params: Promise.resolve({ ticker: 'aapl' }), searchParams: Promise.resolve({}) }));

beforeAll(() => {
  window.matchMedia ??= ((query: string) => ({ matches: false, media: query, onchange: null, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, dispatchEvent: () => false })) as unknown as typeof window.matchMedia;
});

describe('report vs. prior year: backend texts in English', () => {
  it('the backend still sends these sentences and each has an English version', () => {
    for (const [file, text] of BACKEND) {
      expect(readFileSync(file, 'utf8'), `${file}: ${text}`).toContain(`"${text}"`);
      expect(filingsYoyText(text, 'en'), text).not.toMatch(SPANISH);
      expect(filingsYoyText(text, 'es')).toBe(text);
    }
    expect(readFileSync('data-engine/app/services/filing_yoy_service.py', 'utf8')).toContain('f"Sin {form} oficial de la SEC guardado para esta empresa."');
    expect(filingsYoyText('Sin 10-Q oficial de la SEC guardado para esta empresa.', 'en')).toBe('No official SEC 10-Q stored for this company.');
    expect(readFileSync('data-engine/app/services/filing_yoy_service.py', 'utf8')).toContain('SEC_DOWNLOAD_UNAVAILABLE');
    expect(filingsYoyText('Sin 10-K oficial de la SEC guardado para esta empresa.' + SEC_CAUSE, 'en')).toBe('No official SEC 10-K stored for this company.' + SEC_CAUSE_EN);
    expect(filingsYoyText('Sin 10-K oficial de la SEC guardado para esta empresa.' + SEC_CAUSE, 'es')).toBe('Sin 10-K oficial de la SEC guardado para esta empresa.' + SEC_CAUSE);
    expect(filingsYoyText('Sin 10-K oficial de la SEC guardado para esta empresa. Sufijo no reconocido.', 'en')).toBe('Sin 10-K oficial de la SEC guardado para esta empresa. Sufijo no reconocido.');
    expect(filingsYoyText('Texto nuevo.', 'en')).toBe('Texto nuevo.');
    expect(filingsYoyText(undefined, 'en')).toBeUndefined();
  });

  it('no stored report: the reason is in English', async () => {
    researchRequest.mockResolvedValueOnce({ form: '10-K', page: 1, total: 0, status: 'insufficient_data', items: [], reason: 'Sin 10-K oficial de la SEC guardado para esta empresa.' });
    await page();
    expect(screen.getByRole('status')).toHaveTextContent('No official SEC 10-K stored for this company.');
    expect(screen.queryByRole('navigation', { name: 'Report pages' })).not.toBeInTheDocument();
  });

  it('no stored report with the SEC download cause: the reason is in English', async () => {
    researchRequest.mockResolvedValueOnce({ form: '10-K', page: 1, total: 0, status: 'insufficient_data', items: [], reason: 'Sin 10-K oficial de la SEC guardado para esta empresa.' + SEC_CAUSE });
    await page();
    expect(screen.getByRole('status')).toHaveTextContent('No official SEC 10-K stored for this company.' + SEC_CAUSE_EN);
  });

  it('a real backend payload shows section names, reasons, label and missing figures in English', async () => {
    researchRequest.mockResolvedValueOnce({
      status: 'ready', form: '10-K', page: 1, total: 2,
      current: { url: 'https://www.sec.gov/a', published_at: null, reported_period: '2024-12-31' },
      previous: { url: 'https://www.sec.gov/b', published_at: null, reported_period: '2023-12-31' },
      figures: [{ metric: 'revenue', unit: 'USD', current: side('1500000000'), previous: null, label: 'Ingresos', change_pct: null, highlight: false }],
      text: { status: 'partial', method: 'derived_text_diff', label: 'Comparación textual, no materialidad financiera', sections: [
        { section: 'risk_factors', label: 'Factores de riesgo', status: 'insufficient_data', changes: [], reason: 'Sin texto identificable en uno o ambos informes.' },
        { section: 'guidance', label: 'Perspectivas y guidance', status: 'insufficient_data', changes: [], reason: 'Sección demasiado extensa para la comparación acotada.' },
        { section: 'related_parties', label: 'Partes relacionadas', status: 'unchanged', changes: [], change_count: 0, truncated: false },
      ] },
    });
    const { container } = await page();
    expect(screen.getByText('Risk factors')).toBeTruthy();
    expect(screen.getByText('Outlook and guidance')).toBeTruthy();
    expect(screen.getByText('Related parties')).toBeTruthy();
    expect(screen.getByText('Text comparison, not financial materiality')).toBeTruthy();
    expect(screen.getByText('No identifiable text in one or both reports.')).toBeTruthy();
    expect(screen.getByText('Section too long for the bounded comparison.')).toBeTruthy();
    expect(container.textContent).not.toMatch(/N\/D|Factores|Perspectivas|Partes|Comparación|Sin texto|Sección/);
  });

  it('text analysis not generated yet: the reason is in English', async () => {
    researchRequest.mockResolvedValueOnce({
      status: 'ready', form: '10-K', page: 1, total: 2, figures: [], text: null,
      current: { url: null, published_at: null, reported_period: '2024-12-31' },
      previous: { url: null, published_at: null, reported_period: '2023-12-31' },
      text_reason: 'Análisis de texto aún no generado para este informe.',
    });
    await page();
    expect(screen.getByText('Text analysis not generated yet for this report.')).toBeTruthy();
  });
});

it('keeps pagination when a stored filing has no comparable prior-year report', async () => {
  researchRequest.mockResolvedValueOnce({
    form: '10-Q', page: 2, total: 4, status: 'insufficient_data',
    current: { url: null, reported_period: '2025-09-30' }, previous: null,
    reason: 'Sin informe comparable del mismo periodo del año anterior.',
  });
  render(await FilingsYoyPage({
    params: Promise.resolve({ ticker: 'aapl' }), searchParams: Promise.resolve({ form: '10-Q', page: '2' }),
  }));
  expect(screen.getByRole('status')).toHaveTextContent('No comparable report for the same period of the prior year.');
  expect(screen.queryByRole('table')).not.toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Newer' })).toHaveAttribute('href', '/research/AAPL/filings?form=10-Q&page=1');
  expect(screen.getByRole('link', { name: 'Older' })).toHaveAttribute('href', '/research/AAPL/filings?form=10-Q&page=3');
});

it('an out-of-range bookmark recovers without claiming there are no stored reports', async () => {
  researchRequest.mockResolvedValueOnce({
    form: '10-Q', page: 8, total: 4, status: 'insufficient_data', items: [],
    reason: 'Sin 10-Q oficial de la SEC guardado para esta empresa.',
  });
  render(await FilingsYoyPage({
    params: Promise.resolve({ ticker: 'aapl' }), searchParams: Promise.resolve({ form: '10-Q', page: '8' }),
  }));
  expect(screen.getByRole('status')).not.toHaveTextContent('No official SEC 10-Q stored for this company.');
  expect(screen.getByRole('link', { name: 'Newer' })).toHaveAttribute('href', '/research/AAPL/filings?form=10-Q&page=4');
  expect(screen.queryByRole('link', { name: 'Older' })).not.toBeInTheDocument();
  expect(screen.queryByText('8 / 4')).not.toBeInTheDocument();
});
