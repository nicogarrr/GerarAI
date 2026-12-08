import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import TaxAssistant from '@/components/taxes/TaxAssistant';
import type { TaxAssistant as Data } from '@/lib/actions/taxes.actions';

const t = (key: string) => key;

const DATA: Data = {
  fiscal_year: 2025,
  overall: 'atencion',
  disclaimer: 'x',
  steps: [
    { id: 'datos', status: 'ok', detail: 'Hay datos' },
    { id: 'revision_manual', status: 'atencion', detail: 'Revisar casos', count: 3 },
    { id: 'casillas', status: 'bloqueado', detail: 'solo Renta 2025' },
  ],
};

describe('TaxAssistant', () => {
  it('pinta estado global, pasos, detalle del backend y contador', () => {
    render(<TaxAssistant assistant={DATA} t={t} />);
    expect(screen.getByText('taxes.assistant.overall.atencion')).toBeTruthy();
    const items = screen.getAllByRole('listitem');
    expect(items.map((li) => li.getAttribute('data-step'))).toEqual(['datos', 'revision_manual', 'casillas']);
    const review = items[1];
    expect(within(review).getByText('taxes.assistant.steps.revision_manual (3)')).toBeTruthy();
    expect(within(review).getByText('Revisar casos')).toBeTruthy();
    expect(within(review).getByText('taxes.assistant.status.atencion')).toBeTruthy();
    expect(within(items[2]).getByText('solo Renta 2025')).toBeTruthy();
  });

  it('count 0 se muestra (no se oculta como falsy)', () => {
    render(<TaxAssistant assistant={{ ...DATA, steps: [{ id: 'revision_manual', status: 'ok', detail: 'd', count: 0 }] }} t={t} />);
    expect(screen.getByText('taxes.assistant.steps.revision_manual (0)')).toBeTruthy();
  });

  it('null es no disponible, nunca "todo en orden"', () => {
    render(<TaxAssistant assistant={null} t={t} />);
    expect(screen.getByRole('status').textContent).toBe('taxes.assistant.unavailable');
    expect(screen.queryByText('taxes.assistant.overall.ok')).toBeNull();
  });

  it('estado o paso desconocido para esta version cae a sin datos, no a ok', () => {
    const odd = { ...DATA, overall: 'raro', steps: [{ id: 'nuevo', status: 'raro', detail: 'd' }] } as unknown as Data;
    render(<TaxAssistant assistant={odd} t={t} />);
    expect(screen.getByText('taxes.assistant.overall.desconocido')).toBeTruthy();
    const item = screen.getByRole('listitem');
    expect(item.getAttribute('data-status')).toBe('desconocido');
    expect(within(item).getByText('nuevo')).toBeTruthy();
  });

  it('steps que no es lista cuenta como no disponible', () => {
    render(<TaxAssistant assistant={{ ...DATA, steps: undefined } as unknown as Data} t={t} />);
    expect(screen.getByRole('status').textContent).toBe('taxes.assistant.unavailable');
  });

  it('pinta la cola de revision con origen, identificadores y motivo del motor', () => {
    const data = { ...DATA, review_queue: [
      { source: 'ventas', kind: 'over_sell', ticker: 'AAA', reason: 'Vendes mas de lo comprado' },
      { source: 'intereses', kind: 'manual_review', date: '2025-03-01', currency: 'USD', reason: 'Interes sin EUR' },
      { source: 'nuevo', kind: 'x', reason: 'Motivo nuevo' },
    ] } as Data;
    render(<TaxAssistant assistant={data} t={t} />);
    const items = within(screen.getByTestId('review-queue')).getAllByRole('listitem');
    expect(items.map((li) => li.getAttribute('data-source'))).toEqual(['ventas', 'intereses', 'nuevo']);
    // kind conocido: texto traducido por clave; kind desconocido: texto del motor
    expect(items[0].textContent).toBe('taxes.assistant.queue.sources.ventas · AAAtaxes.assistant.queue.reasons.over_sell');
    expect(items[1].textContent).toBe('taxes.assistant.queue.sources.intereses · 2025-03-01 · USDInteres sin EUR');
    expect(items[2].textContent).toBe('nuevoMotivo nuevo');
  });

  const OK_STEPS = [{ id: 'revision_manual', status: 'ok', detail: 'd', count: 0 }] as Data['steps'];

  it('cola vacia con revision_manual ok muestra "sin casos", no una lista', () => {
    render(<TaxAssistant assistant={{ ...DATA, steps: OK_STEPS, review_queue: [] }} t={t} />);
    expect(screen.getByText('taxes.assistant.queue.empty')).toBeTruthy();
    expect(screen.queryByTestId('review-queue')).toBeNull();
  });

  it.each([
    ['review_queue ausente', { steps: OK_STEPS }],
    ['review_queue no es lista', { steps: OK_STEPS, review_queue: { a: 1 } }],
    ['revision_manual desconocido', { steps: [{ id: 'revision_manual', status: 'desconocido', detail: 'd' }], review_queue: [] }],
    ['revision_manual pendiente', { steps: [{ id: 'revision_manual', status: 'pendiente', detail: 'd' }], review_queue: [] }],
    ['sin paso revision_manual', { steps: [], review_queue: [] }],
    ['otro paso ok pero no revision_manual', { steps: [{ id: 'datos', status: 'ok', detail: 'd' }], review_queue: [] }],
  ])('%s: "no evaluada", nunca "sin casos"', (_n, over) => {
    render(<TaxAssistant assistant={{ ...DATA, ...over } as unknown as Data} t={t} />);
    expect(screen.queryByText('taxes.assistant.queue.empty')).toBeNull();
    expect(screen.getByText('taxes.assistant.queue.notEvaluated')).toBeTruthy();
  });

  it('detalle: por codigo traducido; sin codigo o codigo desconocido, el texto del backend', () => {
    const data = { ...DATA, steps: [
      { id: 'datos', status: 'ok', code: 'datos.ok', detail: 'ESPANOL' },
      { id: 'casillas', status: 'bloqueado', code: 'casillas.bloqueado', detail: 'solo Renta 2025' },
      { id: 'tme_borrador', status: 'ok', detail: 'sin codigo' },
    ] } as Data;
    render(<TaxAssistant assistant={data} t={t} />);
    const [a, b, c] = screen.getAllByRole('listitem');
    expect(within(a).queryByText('ESPANOL')).toBeNull();
    expect(within(a).getByText('taxes.assistant.detail.datos_ok')).toBeTruthy();
    expect(within(b).getByText('solo Renta 2025')).toBeTruthy();
    expect(within(c).getByText('sin codigo')).toBeTruthy();
  });

  it('cabecera de la cola sin campos vacios ni "undefined"', () => {
    const data = { ...DATA, review_queue: [{ source: 'ventas', kind: 'k', ticker: null, reason: 'r' }] } as Data;
    render(<TaxAssistant assistant={data} t={t} />);
    const item = within(screen.getByTestId('review-queue')).getByRole('listitem');
    expect(item.textContent).toBe('taxes.assistant.queue.sources.ventasr');
  });
});
