import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AnalystReportThesis } from '@/components/research/AnalystReportThesis';
import { translateMessage } from '@/lib/i18n/translate';
import { hasRows, safeLink, thesisParagraphs, type ThesisV2 } from '@/lib/research/thesis-v2';

const t = ((key: string, vars?: Record<string, string | number>) => translateMessage('es', key, vars)) as Parameters<typeof AnalystReportThesis>[0]['t'];

const thesis: ThesisV2 = {
  status: 'ok', ticker: 'ERF.PA', company: 'Eurofins Scientific SE', version: 'thesis-v2-1', as_of: '2026-11-08',
  fingerprint: 'f'.repeat(64), probability_choice: 'simetrico', probability_reason: 'colas por igual', llm_calls: 2,
  headline: { price: '88,64 €', tir5: '5,5 %', tir10: '5,9 %', base_tir10: '4,9 %', multiple: '15,8x', peers_median: 'N/D', cost_of_equity: '8,1 %' },
  sections: [
    { key: 'introduccion', title: '1. Introducción', text: 'Primer párrafo.\n\nSegundo párrafo.', tables: [
      { title: 'Punto de partida normalizado', head: ['Concepto', 'Valor', 'Fuente'], rows: [['Precio', '88,64 €', 'Cierre'], ['Acciones', '194,0 M', '10-K 2025']],
        links: [null, 'https://www.sec.gov/Archives/edgar/data/1/000000000026000001/'] },
      { title: '', head: [], rows: [] },
    ] },
    { key: 'conclusion', title: '15. Conclusión', text: 'Cierre.', tables: [] },
  ],
  warnings: ['acciones: derivadas de beneficio / BPA'], sources: ['Eurofins Scientific Annual Report 2025'],
};

describe('AnalystReportThesis', () => {
  it.each([
    ['es', 'Pendiente de contrastar'],
    ['en', 'Pending verification'],
  ] as const)('localiza solo el indicativo de cifra retirada (%s)', (locale, label) => {
    const ts: typeof t = (key, vars) => translateMessage(locale, key, vars);
    const text = '90 %, [cifra no verificada]. 60,00 €. [cifra no verificada].';
    const sections = [{ ...thesis.sections[0], text }];
    render(<AnalystReportThesis thesis={{ ...thesis, status: 'stripped', sections }} t={ts} />);
    expect(screen.getByText('90 %, [' + label + ']. 60,00 €. [' + label + '].')).toBeTruthy();
    expect(screen.getByText(thesis.warnings[0])).toBeTruthy();
    expect(sections[0].text).toBe(text);
  });

  it('pinta cabecera, secciones con párrafos, tablas del código, avisos y fuentes', () => {
    render(<AnalystReportThesis thesis={thesis} t={t} />);
    const root = screen.getByTestId('informe-tesis-v2');
    expect(root.className).toContain('print-document');
    expect(within(screen.getByTestId('tesis-v2-headline')).getByText('5,9 %')).toBeTruthy();
    expect(screen.getByRole('heading', { name: '1. Introducción' })).toBeTruthy();
    expect(screen.getByText('Segundo párrafo.')).toBeTruthy();
    expect(screen.getByRole('table', { name: 'Punto de partida normalizado' })).toBeTruthy();
    expect(screen.getAllByRole('table')).toHaveLength(1);
    expect(screen.getByRole('link', { name: '10-K 2025' }).getAttribute('href')).toBe('https://www.sec.gov/Archives/edgar/data/1/000000000026000001/');
    expect(screen.queryByRole('link', { name: 'Cierre' })).toBeNull();
    expect(screen.getByText('acciones: derivadas de beneficio / BPA')).toBeTruthy();
    expect(screen.getByText(/Eurofins Scientific Annual Report 2025/)).toBeTruthy();
  });

  it.each([
    ['es', 'No se asignan probabilidades a los escenarios.'],
    ['en', 'No scenario probabilities apply.'],
  ] as const)('explica el motivo sin ocultar la evaluación cualitativa (%s)', (locale, label) => {
    const ts: typeof t = (key, vars) => translateMessage(locale, key, vars);
    const reason = 'Sin beneficio proyectable';
    const report: ThesisV2 = { ...thesis, probability_status: 'not_applicable', valuation_reason: reason };
    const { rerender } = render(<AnalystReportThesis thesis={report} t={ts} />);
    expect(screen.getByText(label + ' ' + reason)).toBeTruthy();
    expect(screen.queryByText('5,9 %')).toBeNull();
    expect(screen.getByText('Segundo párrafo.')).toBeTruthy();
    expect(screen.queryByText(/colas por igual/)).toBeNull();
    rerender(<AnalystReportThesis thesis={{ ...thesis, probability_status: 'absent' }} t={ts} />);
    expect(screen.queryByText(/colas por igual/)).toBeNull();
    rerender(<AnalystReportThesis thesis={thesis} t={ts} />);
    expect(screen.getByText(/colas por igual/)).toBeTruthy();
  });

  it('sin tesis no pinta nada', () => {
    const { container } = render(<AnalystReportThesis thesis={null} t={t} />);
    expect(container.innerHTML).toBe('');
  });

  it.each([
    ['es', '0 meses', 'sin consumo', 'No evaluable', 'Aportar evidencia', 'Umbral alcanzado', 'Falta el capex del ejercicio'],
    ['en', '0 months', 'No cash burn', 'Not evaluable', 'Add evidence', 'Threshold triggered', 'Missing annual capital expenditure'],
  ] as const)('distingue caja agotada, consumo nulo y falta de evidencia (%s)', (locale, zero, free, missing, action, alarm, why) => {
    const ts: typeof t = (key, vars) => translateMessage(locale, key, vars);
    const table = {
      title: 'Qué vigilar: kill switches',
      head: ['Métrica', 'Umbral', 'Hoy', 'Estado', 'Acción', 'Por qué'],
      rows: [
        ['Riesgo', '< 12 meses', '0 meses', 'saltado', '—', '—'],
        ['Otro', '< 12 meses', 'sin consumo', 'No aplica', '—', '—'],
        ['Periodo anterior', '< 12 meses', 'N/D', 'No evaluable', 'Aportar evidencia', 'sin capex'],
      ],
    };
    const sections = [{ ...thesis.sections[0], key: 'que_vigilar', tables: [table] }];
    render(<AnalystReportThesis thesis={{ ...thesis, sections }} t={ts} />);
    const cells = within(screen.getByRole('table'));
    for (const text of [zero, free, missing, action, alarm, why]) expect(cells.getByText(text)).toBeTruthy();
    expect(table.rows[2][3]).toBe('No evaluable');
  });

  it('helpers puros', () => {
    expect(thesisParagraphs('a\n\n  b  c \n\n\n')).toEqual(['a', 'b c']);
    expect(hasRows({ title: 'x', head: ['a'], rows: [] })).toBe(false);
    expect(safeLink('javascript:alert(1)')).toBeNull();
    expect(safeLink('https://x.y/')).toBe('https://x.y/');
  });
});
