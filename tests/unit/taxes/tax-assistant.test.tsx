import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import TaxAssistantView from '@/components/taxes/TaxAssistant';
import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';
import type { TaxAssistant as Data } from '@/lib/actions/taxes.actions';

const t = (key: string) => key;
const { formatUserDate } = createFormatters('es');
function TaxAssistant(props: Omit<React.ComponentProps<typeof TaxAssistantView>, 'formatUserDate'>) {
  return <TaxAssistantView {...props} formatUserDate={formatUserDate} />;
}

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

  it('paso bloqueado compacto: una fila con detalle y estado, sin caja grande', () => {
    render(<TaxAssistant assistant={DATA} t={t} />);
    const blocked = screen.getAllByRole('listitem')[2];
    expect(blocked.className).toContain('py-1.5');
    expect(blocked.className).not.toContain('flex-col');
    expect(within(blocked).getByText(/solo Renta 2025/)).toBeTruthy();
    expect(within(blocked).getByText('taxes.assistant.status.bloqueado')).toBeTruthy();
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
    expect(items[1].textContent).toBe('taxes.assistant.queue.sources.intereses · 1 mar 2025 · USDInteres sin EUR');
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

  describe('aviso guiado 720', () => {
    const tp = (key: string, vars?: Record<string, string | number>) => (vars ? `${key}${JSON.stringify(vars)}` : key);
    const POINTS = ['threshold_per_category', 'custody_declared_by_user', 'deadline', 'repeat_20k', 'modelo_721_not_evaluated'];
    const guide = (over = {}) => ({
      status: 'atencion', threshold_eur: 50000, categories: ['valores'],
      filing_window: { from: '2026-01-01', to: '2026-03-31' }, points: POINTS,
      modelo_721: { evaluated: false, applies: null },
      sources: ['https://sede.agenciatributaria.gob.es/a', 'https://sede.agenciatributaria.gob.es/b'], ...over,
    });
    const view = (g: unknown) => render(<TaxAssistant assistant={{ ...DATA, guide_720: g } as unknown as Data} t={tp} />);

    it('atencion: pinta aviso, categorias, plazo, puntos y fuentes AEAT', () => {
      view(guide());
      const box = screen.getByTestId('guide-720');
      expect(box.getAttribute('data-status')).toBe('atencion');
      expect(within(box).getByText('taxes.assistant.guide720.over')).toBeTruthy();
      expect(box.textContent).toContain('taxes.assistant.guide720.categories{"list":"taxes.assistant.guide720.c_valores"}');
      expect(box.textContent).toContain('taxes.assistant.guide720.window{"from":"1 ene 2026","to":"31 mar 2026"}');
      expect(Array.from(box.querySelectorAll('li')).map((li) => li.getAttribute('data-point'))).toEqual(POINTS);
      const links = Array.from(box.querySelectorAll('a'));
      expect(links.map((a) => a.getAttribute('href'))).toEqual(['https://sede.agenciatributaria.gob.es/a', 'https://sede.agenciatributaria.gob.es/b']);
      expect(links.every((a) => a.getAttribute('rel') === 'noopener noreferrer' && a.getAttribute('target') === '_blank')).toBe(true);
    });

    it.each([
      ['es', ['Plazo del 721', 'Fuente AEAT 2', 'Frecuencia del 720', 'Plazos del 720']],
      ['en', ['Form 721 deadline', 'AEAT source 2', 'Form 720 frequency', 'Form 720 deadlines']],
    ] as const)('nombra las fuentes por destino, no por orden (%s)', (locale, names) => {
      const root = 'https://sede.agenciatributaria.gob.es/Sede/todas-gestiones/impuestos-tasas/declaraciones-informativas/';
      const form720 = root + 'modelo-720-decla_____sobre-bienes-derechos-extranjero_/';
      const sources = [
        root + 'modelo-721-decla-sobre-monedas-extranjero/preguntas-frecuentes-sobre-modelo-721/plazo-presentacion-modelo-721.html',
        root + 'otro-modelo/plazos-presentacion.html',
        form720 + 'preguntas-frecuentes/frecuencia-presentacion-declaracion.html',
        form720 + 'plazos-presentacion.html?ref=guia#plazos',
      ];
      render(<TaxAssistant assistant={{ ...DATA, guide_720: guide({ sources }) } as Data} t={createTranslator(locale)} />);
      const links = within(screen.getByTestId('guide-720')).getAllByRole('link');
      expect(links.map(link => link.getAttribute('href'))).toEqual(sources);
      links.forEach((link, index) => {
        expect(link).toHaveAccessibleName(names[index]);
        expect(link.classList.contains('min-h-11')).toBe(true);
      });
    });

    it.each([
      ['es', /20\.000 EUR.*última declaración del bloque/i, /baja de un bien o derecho ya declarado/i, /comprobación orientativa/i, /tercero en el extranjero/i],
      ['en', /EUR 20,000.*last filing for that group/i, /disposal or closure.*previously reported/i, /preliminary check/i, /third-party custody abroad/i],
    ] as const)('explica el aumento y otros supuestos del 720 sin determinar obligación (%s)', (locale, increase, closing, provisional, crypto) => {
      render(<TaxAssistant assistant={{ ...DATA, guide_720: guide() } as Data} t={createTranslator(locale)} />);
      const box = screen.getByTestId('guide-720');
      expect(within(box).getByText(provisional)).toBeVisible();
      expect(within(box).getByText(increase)).toHaveTextContent(closing);
      expect(within(box).getByText(crypto)).toBeVisible();
      expect(box).not.toHaveTextContent(/solo repites|you only file again/i);
    });

    it('desconocido: dice que no es un "no" y no afirma obligacion', () => {
      view(guide({ status: 'desconocido', categories: [] }));
      const box = screen.getByTestId('guide-720');
      expect(within(box).getByText('taxes.assistant.guide720.unknown')).toBeTruthy();
      expect(within(box).queryByText('taxes.assistant.guide720.over')).toBeNull();
      expect(box.textContent).not.toContain('guide720.categories');
    });

    it('desconocido con categorias: "sin datos", no "afectadas"; atencion: "afectadas"', () => {
      const { unmount } = view(guide({ status: 'desconocido', categories: ['cuentas'] }));
      const unknown = screen.getByTestId('guide-720').textContent ?? '';
      expect(unknown).toContain('taxes.assistant.guide720.categories_unknown{"list":"taxes.assistant.guide720.c_cuentas"}');
      expect(unknown).not.toContain('guide720.categories{');
      unmount();
      view(guide());
      const over = screen.getByTestId('guide-720').textContent ?? '';
      expect(over).toContain('taxes.assistant.guide720.categories{"list":');
      expect(over).not.toContain('categories_unknown');
    });

    it.each([['null', null], ['ok', guide({ status: 'ok' })], ['estado raro', guide({ status: 'x' })], ['no objeto', 'texto']])(
      '%s: no se pinta el aviso', (_n, g) => {
        view(g);
        expect(screen.queryByTestId('guide-720')).toBeNull();
      },
    );

    it('tolera campos ausentes o mal formados sin romper ni inventar', () => {
      view({ status: 'atencion', categories: 'x', points: ['desconocido', 3, 'deadline'], sources: ['http://evil.example/x', 'https://evil.example', 'https://sede.agenciatributaria.gob.es.otro.com/x', 'https://sede.agenciatributaria.gob.es', 7], filing_window: { from: 1 } });
      const box = screen.getByTestId('guide-720');
      expect(Array.from(box.querySelectorAll('li')).map((li) => li.getAttribute('data-point'))).toEqual(['deadline']);
      expect(box.querySelectorAll('a')).toHaveLength(0);
      expect(box.textContent).not.toContain('guide720.sources');
      expect(box.textContent).not.toContain('guide720.window');
      expect(box.textContent).not.toContain('guide720.categories');
    });

    it('categoria desconocida se muestra tal cual', () => {
      view(guide({ categories: ['valores', 'raro'] }));
      expect(screen.getByTestId('guide-720').textContent).toContain('c_valores, raro');
    });
  });
});
