import React from 'react';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { CompanyEventsPanel } from '@/components/research/CompanyEventsPanel';
import { eventFilings, eventFilingUrl, filingItems, filingLabel, knownHour, meetingFilings } from '@/lib/research/company-events';
import type { CompanyEventsData, CompanyFilingsData } from '@/lib/research/company-events';

const SEC = 'https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm';
const events: CompanyEventsData = {
  ticker: 'NVDA', as_of: '2026-12-05', calendar_status: 'ok', eps_history_status: 'ok',
  next_event: { date: '2027-02-25', hour: 'amc', quarter: 4, year: 2027, eps_estimate: 1.5, revenue_estimate: null, source: 'Finnhub' },
  history: [{ period: '2026-10-31', quarter: 3, year: 2026, eps_estimate: 1.2, eps_actual: null, revenue_estimate: null, revenue_actual: null, eps_surprise_percent: null, source: 'Finnhub' }],
  source: 'Finnhub', note: null,
};
const filing = (over: Partial<CompanyFilingsData['filings'][number]>) => ({ form: '8-K', filed_at: '2026-11-19', period: null, accession: 'A1', url: SEC, source: 'SEC EDGAR', ...over });
const filings: CompanyFilingsData = { ticker: 'NVDA', as_of: '2026-12-05', sec_status: 'ok', source: 'SEC EDGAR', note: null, filings: [
  filing({ accession: 'A1', filed_at: '2026-11-19' }),
  filing({ accession: 'A2', form: 'DEF 14A', filed_at: '2026-05-10' }),
  filing({ accession: 'A3', form: '4', filed_at: '2026-12-01' }),
  filing({ accession: 'A4', form: '10-Q', filed_at: '2026-11-20', url: 'https://evil.example/x' }),
] };

beforeEach(() => { vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })); });

describe('CompanyEventsPanel', () => {
  it('pinta próxima fecha, franja conocida y N/D donde la fuente no da cifra (nunca 0)', () => {
    render(<CompanyEventsPanel data={{ events, filings }} locale="es" />);
    expect(screen.getByText(/2027-02-25/)).toBeInTheDocument();
    expect(screen.getByText(/tras el cierre/)).toBeInTheDocument();
    expect(screen.getByText(/T4 2027/)).toBeInTheDocument();
    // Finnhub no da la unidad de revenue_estimate verificada: no se pinta ninguna cifra de ingresos.
    expect(document.body.textContent).not.toMatch(/ingresos/i);
    expect(screen.getByText(/BPA real N\/D/i)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/BPA real 0|estimado 0/);
  });
  it('lista solo formularios de evento, recientes primero, con enlace solo a sec.gov/Archives', () => {
    render(<CompanyEventsPanel data={{ events, filings }} locale="es" />);
    const items = Array.from(document.querySelectorAll('li:not([data-testid])')).map((li) => li.textContent ?? '');
    const forms = items.filter((x) => /Abrir en la SEC|sin enlace verificado/.test(x));
    expect(forms.map((x) => x.split(' · ')[0])).toEqual(['10-Q', '8-K', 'DEF 14A']);
    expect(screen.getAllByRole('link', { name: 'Abrir en la SEC' })).toHaveLength(3); // 2 en la lista + 1 DEF 14A en Juntas
    expect(screen.getAllByText('sin enlace verificado')).toHaveLength(1);
    expect(screen.queryByText(/^4 ·/)).toBeNull();
  });
  it('estados honestos: fuentes caídas, parcial y sin datos', () => {
    const { rerender } = render(<CompanyEventsPanel data={{ events: null, filings: null }} locale="es" />);
    expect(screen.getByText(/Calendario de resultados no disponible/)).toBeInTheDocument();
    expect(screen.getByText(/Historial de resultados no disponible/)).toBeInTheDocument();
    expect(screen.getAllByText(/Índice de la SEC no disponible/)).toHaveLength(2);
    rerender(<CompanyEventsPanel data={{ events: { ...events, calendar_status: 'partial', next_event: null, history: [] }, filings: { ...filings, sec_status: 'partial', filings: [] } }} locale="es" />);
    expect(screen.getByText(/Calendario parcial/)).toBeInTheDocument();
    expect(screen.getByText(/Sin próxima fecha en el calendario/)).toBeInTheDocument();
    expect(screen.getByText(/Sin historial de resultados en la fuente/)).toBeInTheDocument();
    expect(screen.getByText(/Índice SEC parcial/)).toBeInTheDocument();
    expect(screen.getByText(/Sin filings 8-K/)).toBeInTheDocument();
  });
  it('inglés', () => {
    render(<CompanyEventsPanel data={{ events, filings }} locale="en" />);
    expect(screen.getByText('Events and results')).toBeInTheDocument();
    expect(screen.getByText(/after market close/)).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'Open on SEC' })).toHaveLength(3);
  });
});

describe('estados con cuerpo presente', () => {
  it('calendar_status unavailable con cuerpo: dice no disponible y no pinta fecha', () => {
    render(<CompanyEventsPanel data={{ events: { ...events, calendar_status: 'unavailable' }, filings }} locale="es" />);
    expect(screen.getByText(/Calendario de resultados no disponible/)).toBeInTheDocument();
    expect(screen.queryByText(/2027-02-25/)).toBeNull();
  });
  it('estimación de BPA nula sale N/D, no 0', () => {
    render(<CompanyEventsPanel data={{ events: { ...events, next_event: { ...events.next_event!, eps_estimate: null } }, filings }} locale="es" />);
    expect(screen.getByText(/estimación BPA N\/D/i)).toBeInTheDocument();
  });
  it('SEC unavailable: sin filings dice no disponible; con filings guardados los lista', () => {
    const { rerender } = render(<CompanyEventsPanel data={{ events, filings: { ...filings, sec_status: 'unavailable', filings: [] } }} locale="es" />);
    expect(screen.getByText(/Índice de la SEC no disponible/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={{ events, filings: { ...filings, sec_status: 'unavailable' } }} locale="es" />);
    expect(screen.queryByText(/Índice de la SEC no disponible/)).toBeNull();
    expect(screen.getAllByRole('link', { name: 'Abrir en la SEC' })).toHaveLength(3); // 2 en la lista + 1 DEF 14A en Juntas
  });
});

describe('getCompanyEventsHub', () => {
  it('ticker inválido no llama al motor; fallo de una fuente = null solo de esa', async () => {
    vi.resetModules();
    const request = vi.fn(async (path: string) => { if (path.endsWith('/filings')) throw new Error('down'); return events; });
    vi.doMock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({}) }));
    vi.doMock('@/lib/research/client', () => ({ researchRequest: request }));
    const { getCompanyEventsHub } = await import('@/lib/actions/company-events.actions');
    expect(await getCompanyEventsHub('../x?y')).toEqual({ events: null, filings: null });
    expect(request).not.toHaveBeenCalled();
    expect(await getCompanyEventsHub(' nvda ')).toEqual({ events, filings: null });
    expect(request).toHaveBeenCalledWith('/api/companies/NVDA/events', expect.anything());
    vi.doUnmock('@/lib/research/client');
  });
});

describe('regla N/D nunca 0 y enlaces seguros', () => {
  it('estimación de BPA nula en el historial sale N/D', () => {
    render(<CompanyEventsPanel data={{ events: { ...events, history: [{ ...events.history[0], eps_actual: 1.1, eps_estimate: null }] }, filings }} locale="es" />);
    expect(screen.getByText(/BPA real 1,10 frente a estimado N\/D/)).toBeInTheDocument();
  });
  it('filed_at nulo en un filing sale N/D', () => {
    render(<CompanyEventsPanel data={{ events, filings: { ...filings, filings: [filing({ accession: 'N1', filed_at: null })] } }} locale="es" />);
    const row = Array.from(document.querySelectorAll('li:not([data-testid])')).find((li) => /^8-K/.test(li.textContent ?? ''));
    expect(row?.textContent).toMatch(/^8-K · N\/D · /);
    expect(row?.textContent).not.toMatch(/ 0 · /);
  });
  it('todo enlace externo abre en pestaña nueva con noopener noreferrer', () => {
    render(<CompanyEventsPanel data={{ events, filings }} locale="es" />);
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
    render(<CompanyEventsPanel data={{ events, filings: data }} locale="es" />);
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
    const { rerender } = render(<CompanyEventsPanel data={{ events, filings: data }} locale="es" />);
    const rows = screen.getAllByTestId('meeting-row').map((r) => r.textContent ?? '');
    expect(rows[0]).toMatch(/Resultado de votaciones \(8-K Item 5\.07\) · presentado el 2026-06-01/);
    expect(rows[1]).toMatch(/Proxy de la junta \(DEF 14A\)/);
    expect(screen.getByText(/La fecha de celebración de la junta consta en el propio documento/)).toBeInTheDocument();
    expect(screen.getByText(/resultado de votaciones de la junta/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={{ events, filings: { ...filings, filings: [] } }} locale="es" />);
    expect(screen.queryAllByTestId('meeting-row')).toHaveLength(0);
    expect(screen.getByText(/no confirma que no haya habido junta/)).toBeInTheDocument();
    rerender(<CompanyEventsPanel data={{ events, filings: null }} locale="es" />);
    expect(screen.getAllByText(/Índice de la SEC no disponible/)).toHaveLength(2);
  });
});
