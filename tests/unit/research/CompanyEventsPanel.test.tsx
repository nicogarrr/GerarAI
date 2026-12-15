import React from 'react';
import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { CompanyEventsPanel } from '@/components/research/CompanyEventsPanel';
import { eventFilings, eventFilingUrl, filingItems, filingLabel, knownHour, materialKind, meetingFilings, splitRatioLabel } from '@/lib/research/company-events';
import type { CompanyEventsData, CompanyFilingsData, CompanyResultsMaterials, CompanySplitsData } from '@/lib/research/company-events';

const SEC = 'https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm';
const events: CompanyEventsData = {
  ticker: 'NVDA', as_of: '2026-12-05', calendar_status: 'ok', eps_history_status: 'ok',
  next_event: { date: '2027-02-25', hour: 'amc', quarter: 4, year: 2027, eps_estimate: 1.5, revenue_estimate: null, source: 'Finnhub' },
  history: [{ period: '2026-10-31', quarter: 3, year: 2026, eps_estimate: 1.2, eps_actual: null, revenue_estimate: null, revenue_actual: null, eps_surprise_percent: null, source: 'Finnhub' }],
  source: 'Finnhub', note: null,
};
const doc = (kind: string, exhibit: string, url = SEC) => ({ kind, label: 'x', exhibit, url });
const MAT: CompanyResultsMaterials = { ticker: 'NVDA', as_of: '2026-12-05', status: 'ok', source: 'SEC EDGAR', items: [
  { status: 'ok', filed_at: '2026-11-19', filing_url: SEC, accession: 'M1', form: '8-K', period_label: 'Oct/2026', documents: [doc('nota_prensa', 'EX-99.1'), doc('presentacion', 'EX-99.2'), doc('otro', 'EX-99.3', 'https://evil.example/x.pdf')] },
  { status: 'periodo_no_verificado', filed_at: '2026-10-02', filing_url: SEC, accession: 'M2', form: '8-K', period_label: null, documents: [] },
  { status: 'no_disponible', filed_at: '2026-07-22', filing_url: null, accession: 'M3', form: '8-K', period_label: null, documents: [] },
  { status: 'ok', filed_at: null, filing_url: SEC, accession: 'M4', form: '8-K', period_label: 'Jan/2026', partial: true, documents: [doc('nota_prensa', 'EX-99.1')] },
] };
const filing = (over: Partial<CompanyFilingsData['filings'][number]>) => ({ form: '8-K', filed_at: '2026-11-19', period: null, accession: 'A1', url: SEC, source: 'SEC EDGAR', ...over });
const SPLITS: CompanySplitsData = { ticker: 'NVDA', as_of: '2026-12-05', count: 2, source: 'corporate_actions', events: [
  { id: 1, action_type: 'split', effective_date: '2024-06-07', ratio: 10, description: '', applied: false, source: 'yahoo' },
  { id: 2, action_type: 'reverse_split', effective_date: '2015-01-02', ratio: 0.1, description: '', applied: false, source: 'yahoo' },
] };
const filings: CompanyFilingsData = { ticker: 'NVDA', as_of: '2026-12-05', sec_status: 'ok', source: 'SEC EDGAR', note: null, filings: [
  filing({ accession: 'A1', filed_at: '2026-11-19' }),
  filing({ accession: 'A2', form: 'DEF 14A', filed_at: '2026-05-10' }),
  filing({ accession: 'A3', form: '4', filed_at: '2026-12-01' }),
  filing({ accession: 'A4', form: '10-Q', filed_at: '2026-11-20', url: 'https://evil.example/x' }),
] };

beforeEach(() => { vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })); });

describe('CompanyEventsPanel', () => {
  it('pinta próxima fecha, franja conocida y N/D donde la fuente no da cifra (nunca 0)', () => {
    render(<CompanyEventsPanel data={{ events, filings , materials: null, splits: null}} locale="es" />);
    expect(screen.getByText(/2027-02-25/)).toBeInTheDocument();
    expect(screen.getByText(/tras el cierre/)).toBeInTheDocument();
    expect(screen.getByText(/T4 2027/)).toBeInTheDocument();
    // Finnhub no da la unidad de revenue_estimate verificada: no se pinta ninguna cifra de ingresos.
    expect(document.body.textContent).not.toMatch(/ingresos/i);
    expect(screen.getByText(/BPA real N\/D/i)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/BPA real 0|estimado 0/);
  });
  it('lista solo formularios de evento, recientes primero, con enlace solo a sec.gov/Archives', () => {
    render(<CompanyEventsPanel data={{ events, filings , materials: null, splits: null}} locale="es" />);
    const items = Array.from(document.querySelectorAll('li:not([data-testid])')).map((li) => li.textContent ?? '');
    const forms = items.filter((x) => /Abrir en la SEC|sin enlace de fuente disponible/.test(x));
    expect(forms.map((x) => x.split(' · ')[0])).toEqual(['10-Q', '8-K', 'DEF 14A']);
    expect(screen.getAllByRole('link', { name: 'Abrir en la SEC' })).toHaveLength(3); // 2 en la lista + 1 DEF 14A en Juntas
    expect(screen.getAllByText('sin enlace de fuente disponible')).toHaveLength(1);
    expect(screen.queryByText(/^4 ·/)).toBeNull();
  });
  it('estados honestos: fuentes caídas, parcial y sin datos', () => {
    const { rerender } = render(<CompanyEventsPanel data={{ events: null, filings: null , materials: null, splits: null}} locale="es" />);
    expect(screen.getByText(/Calendario de resultados no disponible/)).toBeInTheDocument();
    expect(screen.getByText(/Historial de resultados no disponible/)).toBeInTheDocument();
    expect(screen.getAllByText(/Índice de la SEC no disponible/)).toHaveLength(2);
    rerender(<CompanyEventsPanel data={{ events: { ...events, calendar_status: 'partial', next_event: null, history: [] }, filings: { ...filings, sec_status: 'partial', filings: [] } , materials: null, splits: null}} locale="es" />);
    expect(screen.getByText(/Calendario parcial/)).toBeInTheDocument();
    expect(screen.queryByText(/No se pudo verificar la próxima fecha/)).not.toBeInTheDocument();
    expect(screen.queryByText(/No se pudo verificar el historial de resultados/)).not.toBeInTheDocument();
    expect(screen.getByText(/El histórico de resultados es parcial/)).toBeInTheDocument();
    expect(screen.getAllByText(/Índice SEC parcial/)).toHaveLength(2);
    expect(within(screen.getByRole('region', { name: /Juntas/ })).getByText(/Índice SEC parcial/)).toBeInTheDocument();
    expect(screen.queryByText(/No se pudieron verificar filings 8-K/)).not.toBeInTheDocument();
  });
  it('inglés', () => {
    render(<CompanyEventsPanel data={{ events, filings , materials: null, splits: null}} locale="en" />);
    // #7917 quitó el título propio del panel: la ficha ya pinta el h2.
    // El primer h3 del panel es el de la próxima fecha.
    expect(screen.getByText('Next results')).toBeInTheDocument();
    expect(screen.getByText(/after market close/)).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'Open on SEC' })).toHaveLength(3);
  });
});

describe('estados con cuerpo presente', () => {
  it('calendar_status unavailable con cuerpo: dice no disponible y no pinta fecha', () => {
    render(<CompanyEventsPanel data={{ events: { ...events, calendar_status: 'unavailable' }, filings , materials: null, splits: null}} locale="es" />);
    expect(screen.getByText(/Calendario de resultados no disponible/)).toBeInTheDocument();
    expect(screen.queryByText(/2027-02-25/)).toBeNull();
  });
  it('estimación de BPA nula sale N/D, no 0', () => {
    render(<CompanyEventsPanel data={{ events: { ...events, next_event: { ...events.next_event!, eps_estimate: null } }, filings , materials: null, splits: null}} locale="es" />);
    expect(screen.getByText(/estimación BPA N\/D/i)).toBeInTheDocument();
  });
  it('SEC unavailable: sin filings dice no disponible; con filings guardados los lista', () => {
    const { rerender } = render(<CompanyEventsPanel data={{ events, filings: { ...filings, sec_status: 'unavailable', filings: [] } , materials: null, splits: null}} locale="es" />);
    expect(screen.getAllByText(/Índice de la SEC no disponible/)).toHaveLength(2);
    rerender(<CompanyEventsPanel data={{ events, filings: { ...filings, sec_status: 'unavailable' } , materials: null, splits: null}} locale="es" />);
    expect(screen.queryByText(/Índice de la SEC no disponible/)).toBeNull();
    expect(screen.getAllByRole('link', { name: 'Abrir en la SEC' })).toHaveLength(3); // 2 en la lista + 1 DEF 14A en Juntas
  });
});

describe('getCompanyEventsHub', () => {
  it('ticker inválido no llama al motor; fallo de una fuente = null solo de esa', async () => {
    vi.resetModules();
    const request = vi.fn(async (path: string) => { if (path.endsWith('/filings')) throw new Error('down'); if (path.includes('/results-materials')) return MAT; if (path.endsWith('/splits')) return SPLITS; return events; });
    vi.doMock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({}) }));
    vi.doMock('@/lib/research/client', () => ({ researchRequest: request }));
    const { getCompanyEventsHub } = await import('@/lib/actions/company-events.actions');
    expect(await getCompanyEventsHub('../x?y')).toEqual({ events: null, filings: null, materials: null, splits: null });
    expect(request).not.toHaveBeenCalled();
    expect(await getCompanyEventsHub(' nvda ')).toEqual({ events, filings: null, materials: MAT, splits: SPLITS });
    expect(request).toHaveBeenCalledWith('/api/companies/NVDA/events', expect.anything());
    expect(request).toHaveBeenCalledWith('/api/companies/NVDA/results-materials?limit=6', expect.anything());
    expect(request).toHaveBeenCalledWith('/api/companies/NVDA/splits', expect.anything());
    vi.doUnmock('@/lib/research/client');
  });
});

describe('regla N/D nunca 0 y enlaces seguros', () => {
  it('estimación de BPA nula en el historial sale N/D', () => {
    render(<CompanyEventsPanel data={{ events: { ...events, history: [{ ...events.history[0], eps_actual: 1.1, eps_estimate: null }] }, filings , materials: null, splits: null}} locale="es" />);
    expect(screen.getByText(/BPA real 1,10 frente a estimado N\/D/)).toBeInTheDocument();
  });
  it('filed_at nulo en un filing sale N/D', () => {
    render(<CompanyEventsPanel data={{ events, filings: { ...filings, filings: [filing({ accession: 'N1', filed_at: null })] } , materials: null, splits: null}} locale="es" />);
    const row = Array.from(document.querySelectorAll('li:not([data-testid])')).find((li) => /^8-K/.test(li.textContent ?? ''));
    expect(row?.textContent).toMatch(/^8-K · N\/D · /);
    expect(row?.textContent).not.toMatch(/ 0 · /);
  });
  it('todo enlace externo abre en pestaña nueva con noopener noreferrer', () => {
    render(<CompanyEventsPanel data={{ events, filings , materials: null, splits: null}} locale="es" />);
    const links = screen.getAllByRole('link', { name: 'Abrir en la SEC' });
    expect(links.length).toBeGreaterThan(0);
    for (const a of links) {
      expect(a).toHaveAttribute('target', '_blank');
      expect(a.getAttribute('rel')).toBe('noopener noreferrer');
    }
  });
});

describe('helpers', () => {
  it('knownHour solo acepta bmo/amc', () => {
    expect(knownHour('BMO')).toBe('bmo');
    expect(knownHour('dmh')).toBeNull();
    expect(knownHour(null)).toBeNull();
  });
  it('eventFilingUrl rechaza hosts y rutas ajenas', () => {
    expect(eventFilingUrl(SEC)).toBe(SEC);
    expect(eventFilingUrl('https://www.sec.gov/cgi-bin/browse-edgar')).toBeNull();
    expect(eventFilingUrl('http://www.sec.gov/Archives/edgar/data/1/x.htm')).toBeNull();
    expect(eventFilingUrl(undefined)).toBeNull();
  });
  it('eventFilings recorta a 12 y tolera null', () => {
    expect(eventFilings(null)).toEqual([]);
    const many = { ...filings, filings: Array.from({ length: 20 }, (_, i) => filing({ accession: `X${i}`, filed_at: `2026-01-${String(i + 1).padStart(2, '0')}` })) };
    const out = eventFilings(many);
    expect(out).toHaveLength(12);
    expect(out[0].accession).toBe('X19');
  });
});

describe('juntas: N/D nunca 0', () => {
  it('filed_at nulo en una fila de junta sale N/D', () => {
    const data: CompanyFilingsData = { ...filings, filings: [filing({ accession: 'V9', items: '5.07', filed_at: null })] };
    render(<CompanyEventsPanel data={{ events, filings: data , materials: null, splits: null}} locale="es" />);
    expect(screen.getByTestId('meeting-row').textContent).toMatch(/presentado el N\/D/);
  });
});

describe('juntas y etiquetas de filing', () => {
  const mk = (over: Partial<CompanyFilingsData['filings'][number]>) => filing({ accession: 'Z', ...over });
  it('etiqueta por formulario o Item exacto; 15.07 no es 5.07; sin items no se etiqueta', () => {
    expect(filingLabel(mk({ form: 'DEF 14A' }))).toBe('proxy');
    expect(filingLabel(mk({ form: '8-K/A', items: '5.07' }))).toBe('vote');
    expect(filingLabel(mk({ items: '5.07,9.01' }))).toBe('vote');
    expect(filingLabel(mk({ items: '2.02, 9.01' }))).toBe('results');
    expect(filingLabel(mk({ items: '5.07,2.02' }))).toBe('vote');
    expect(filingLabel(mk({ items: '15.07' }))).toBeNull();
    expect(filingLabel(mk({ items: null }))).toBeNull();
    expect(filingLabel(mk({ form: '10-Q', items: '5.07' }))).toBeNull();
    expect(filingItems(mk({ items: ' 5.07 , ,9.01' }))).toEqual(['5.07', '9.01']);
    expect(filingItems(mk({}))).toEqual([]);
  });
  it('meetingFilings: solo proxy y 5.07, recientes primero, máximo 6', () => {
    const data: CompanyFilingsData = { ...filings, filings: [
      mk({ accession: 'P1', form: 'DEF 14A', filed_at: '2026-04-01' }),
      mk({ accession: 'V1', items: '5.07', filed_at: '2026-06-01' }),
      mk({ accession: 'R1', items: '2.02', filed_at: '2026-07-01' }),
      ...Array.from({ length: 8 }, (_, i) => mk({ accession: `Q${i}`, form: 'DEF 14A', filed_at: `2020-01-0${i + 1}` })),
    ] };
    const out = meetingFilings(data);
    expect(out).toHaveLength(6);
    expect(out.slice(0, 2).map((f) => f.accession)).toEqual(['V1', 'P1']);
    expect(out.some((f) => f.accession === 'R1')).toBe(false);
    expect(meetingFilings(null)).toEqual([]);
  });
  it('el panel muestra la sección Juntas con aviso de que no se lee la fecha de la junta; vacía dice que no confirma', () => {
    const data: CompanyFilingsData = { ...filings, filings: [mk({ accession: 'V1', items: '5.07', filed_at: '2026-06-01' }), mk({ accession: 'P1', form: 'DEF 14A', filed_at: '2026-04-01' })] };
    const { rerender } = render(<CompanyEventsPanel data={{ events, filings: data , materials: null, splits: null}} locale="es" />);
    const rows = screen.getAllByTestId('meeting-row').map((r) => r.textContent ?? '');
    expect(rows[0]).toMatch(/Resultado de votaciones \(8-K Item 5\.07\) · presentado el 2026-06-01/);
    expect(rows[1]).toMatch(/Proxy de la junta \(DEF 14A\)/);
    expect(screen.getByText(/La fecha de celebración de la junta consta en el propio documento/)).toBeInTheDocument();
    expect(screen.getByText(/resultado de votaciones de la junta/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={{ events, filings: { ...filings, filings: [] } , materials: null, splits: null}} locale="es" />);
    expect(screen.queryAllByTestId('meeting-row')).toHaveLength(0);
    expect(screen.getByText(/No se pudo verificar un proxy ni resultados de votaciones/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={{ events, filings: null , materials: null, splits: null}} locale="es" />);
    expect(screen.getAllByText(/Índice de la SEC no disponible/)).toHaveLength(2);
  });
});

describe('Notas y presentaciones (EDGAR en vivo)', () => {
  const hub = (materials: CompanyResultsMaterials | null) => ({ events, filings, materials, splits: null });
  it('lista cada resultado con su cierre, tipo de anexo y enlace solo a sec.gov', () => {
    render(<CompanyEventsPanel data={hub(MAT)} locale="es" />);
    const rows = screen.getAllByTestId('materials-row');
    expect(rows).toHaveLength(4);
    expect(rows[0].textContent).toMatch(/2026-11-19 · cierre Oct\/2026/);
    expect(within(rows[0]).getByRole('link', { name: 'Nota de resultados (EX-99.1)' })).toHaveAttribute('href', SEC);
    expect(within(rows[0]).getByRole('link', { name: 'Presentación (EX-99.2)' })).toHaveAttribute('href', SEC);
    expect(within(rows[0]).queryByRole('link', { name: /EX-99\.3/ })).toBeNull();
    expect(rows[0].textContent).toMatch(/Documento SEC \(EX-99\.3\): sin enlace de fuente disponible/);
    for (const a of within(rows[0]).getAllByRole('link')) expect(a.getAttribute('rel')).toBe('noopener noreferrer');
  });
  it('estados por resultado: sin periodo verificado, no disponible, parcial y fecha nula N/D', () => {
    render(<CompanyEventsPanel data={hub(MAT)} locale="es" />);
    const rows = screen.getAllByTestId('materials-row');
    expect(rows[1].textContent).toMatch(/ningún anexo declara un cierre reciente: sin enlace/);
    expect(within(rows[1]).queryAllByRole('link')).toHaveLength(0);
    expect(rows[2].textContent).toMatch(/material no disponible ahora/);
    expect(rows[3].textContent).toMatch(/^N\/D · cierre Jan\/2026/);
    expect(rows[3].textContent).toMatch(/puede faltar algún anexo/);
    expect(rows[3].textContent).not.toMatch(/^0/);
  });
  it('estados globales: caída, sin cobertura (no es ausencia), vacío y pie solo con datos', () => {
    const { rerender } = render(<CompanyEventsPanel data={hub(null)} locale="es" />);
    expect(screen.getByText(/Material de resultados no disponible ahora/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={hub({ ...MAT, status: 'no_disponible', items: [] })} locale="es" />);
    expect(screen.getByText(/Material de resultados no disponible ahora/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={hub({ ...MAT, status: 'sin_cobertura_sec', items: [] })} locale="es" />);
    expect(screen.getByText(/No se afirma que no haya material/)).toBeInTheDocument();
    expect(screen.queryByText(/Solo se enlaza el anexo cuyo propio texto/)).toBeNull();
    rerender(<CompanyEventsPanel data={hub({ ...MAT, items: [] })} locale="es" />);
    expect(screen.getByText(/No se pudo verificar un 8-K de resultados \(Item 2\.02\)/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={hub(MAT)} locale="es" />);
    expect(screen.getByText(/Solo se enlaza el anexo cuyo propio texto/)).toBeInTheDocument();
  });
  it('inglés', () => {
    render(<CompanyEventsPanel data={hub(MAT)} locale="en" />);
    expect(screen.getByText('Results releases and presentations')).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'Earnings release (EX-99.1)' }).length).toBeGreaterThan(0);
    expect(screen.getByRole('link', { name: 'Presentation (EX-99.2)' })).toBeInTheDocument();
  });
  it('materialKind: lo desconocido es documento genérico', () => {
    expect(materialKind('nota_prensa')).toBe('nota_prensa');
    expect(materialKind('presentacion')).toBe('presentacion');
    expect(materialKind('documento')).toBe('documento');
    expect(materialKind('cualquier-cosa')).toBe('documento');
  });
});

describe('juntas: sugerencias del auditor de #6884', () => {
  const mk = (over: Partial<CompanyFilingsData['filings'][number]>) => filing({ accession: 'J', ...over });
  it('DEFA14A y DEFM14A no se etiquetan como proxy ni entran en Juntas', () => {
    expect(filingLabel(mk({ form: 'DEFA14A' }))).toBeNull();
    expect(filingLabel(mk({ form: 'DEFM14A' }))).toBeNull();
    expect(filingLabel(mk({ form: 'def 14a' }))).toBe('proxy');
    expect(meetingFilings({ ...filings, filings: [mk({ accession: 'A', form: 'DEFA14A' }), mk({ accession: 'B', form: 'DEFM14A' })] })).toEqual([]);
  });
  it('una fila de junta con URL fuera de sec.gov/Archives sale sin enlace', () => {
    const data: CompanyFilingsData = { ...filings, filings: [mk({ accession: 'J1', form: 'DEF 14A', url: 'https://evil.example/proxy.htm' })] };
    render(<CompanyEventsPanel data={{ events, filings: data, materials: null, splits: null }} locale="es" />);
    const row = screen.getByTestId('meeting-row');
    expect(within(row).queryByRole('link')).toBeNull();
    expect(row.textContent).toMatch(/sin enlace de fuente disponible/);
  });
});

describe('splits', () => {
  const hubWithSplits = (splits: CompanySplitsData | null) => ({ events, filings, materials: null, splits });
  it('lista los splits con ratio y fecha; el inverso se dice como tal y nunca se inventa un ratio', () => {
    render(<CompanyEventsPanel data={hubWithSplits(SPLITS)} locale="es" ticker="NVDA" refreshSplitsAction={vi.fn(async () => {})} />);
    expect(screen.getByText(/10:1 · 2024-06-07/)).toBeInTheDocument();
    expect(screen.getByText(/1:10 · 2015-01-02 · split inverso/)).toBeInTheDocument();
    const splits = within(screen.getByRole('region', { name: 'Splits' }));
    expect(splits.getAllByText('Yahoo Finance')).toHaveLength(2);
    expect(splits.queryByText('yahoo')).not.toBeInTheDocument();
    expect(screen.getByText(/Los splits registrados ajustan el PER y el BPA TTM/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Buscar splits' })).toBeInTheDocument();
  });
  it('sin splits registrados lo dice; con la fuente caída lo dice sin esconderlo', () => {
    const { rerender } = render(<CompanyEventsPanel data={hubWithSplits({ ...SPLITS, count: 0, events: [] })} locale="es" />);
    expect(screen.getByText(/Sin splits registrados para NVDA/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={hubWithSplits(null)} locale="es" />);
    expect(screen.getByText(/Splits no disponibles ahora/)).toBeInTheDocument();
  });
  it('splitRatioLabel: 10:1, 1:10 en inverso, N/D sin ratio válido', () => {
    expect(splitRatioLabel(10, 'split')).toBe('10:1');
    expect(splitRatioLabel(0.1, 'reverse_split')).toBe('1:10');
    expect(splitRatioLabel(null, 'split')).toBeNull();
    expect(splitRatioLabel(0, 'split')).toBeNull();
    expect(splitRatioLabel(-2, 'split')).toBeNull();
  });
});
