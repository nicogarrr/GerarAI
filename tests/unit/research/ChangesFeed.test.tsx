import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ChangesFeed } from '@/components/research/ChangesFeed';

const actOnTriggeredAlert = vi.hoisted(() => vi.fn(async () => ({})));
vi.mock('@/lib/actions/alerts.actions', () => ({ actOnTriggeredAlert }));
import { ExpectationsList, type ExpectationRow } from '@/components/research/ExpectationsList';
import { DocumentsList } from '@/components/research/DocumentsList';

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
});

const mk = (id: number) => ({
  id, company_id: 1, from_version_id: null, to_version_id: null, change_type: 'news_material_update', impact_direction: 'positive',
  materiality_score: 60, summary: `Suceso ${id}`, affected_claim_ids: [], affected_metrics: [], requires_review: false,
  created_at: `2026-10-${String(id % 28 + 1).padStart(2, '0')}T10:00:00Z`, updated_at: '',
});

describe('ChangesFeed', () => {
  it('muestra 10 sucesos por página y permite avanzar', () => {
    render(<ChangesFeed alerts={[]} changes={Array.from({ length: 25 }, (_, i) => mk(i + 1))} reviews={[]} ticker="ASTS" />);
    expect(screen.getAllByTestId('change-event')).toHaveLength(10);
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(screen.getByText(/Página 2 de 3/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(screen.getAllByTestId('change-event')).toHaveLength(5);
  });
  it('el enlace «Ver la tesis» tiene caja táctil de 44px (375px)', () => {
    render(<ChangesFeed alerts={[]} changes={[mk(1)]} reviews={[]} ticker="AAPL" />);
    const link = screen.getByRole('link', { name: 'Ver la tesis' });
    // Enlace independiente: inline-flex min-h-11 items-center (contrato 44px).
    expect(link.className).toContain('inline-flex');
    expect(link.className).toContain('min-h-11');
    expect(link.className).toContain('items-center');
  });
  it('«Revisiones abiertas» es un filtro y conserva el registro original dentro', () => {
    const reviews = [{ id: 7, title: 'Revisar guía', summary: '', status: 'open', thesis_change_id: 1, news_event_id: null, created_at: '2026-10-02T00:00:00Z' }];
    render(<ChangesFeed alerts={[]} changes={[mk(1), mk(2)]} reviews={reviews} ticker="ASTS" />);
    fireEvent.click(screen.getByRole('button', { name: /Revisiones abiertas \(1\)/ }));
    const cards = screen.getAllByTestId('change-event');
    expect(cards).toHaveLength(1);
    expect(within(cards[0]).getByText('Revisar guía')).toBeTruthy();
    expect(within(cards[0]).getByRole('button', { name: 'Abrir en el Cerebro' })).toBeTruthy();
  });
  it('tesis viva: la tarjeta abre la fuente exacta y termina en decisión', async () => {
    const alerts = [{
      id: 9, review_id: null, severity: 'high', status: 'open',
      message: 'Salta un criterio de invalidación de la tesis',
      created_at: '2026-10-02T00:00:00Z',
      source_url: 'https://www.sec.gov/Archives/edgar/data/1/0001/pool-20251231.htm',
    }];
    render(<ChangesFeed alerts={alerts} changes={[mk(1)]} reviews={[]} ticker="POOL" />);
    const source = screen.getByRole('link', { name: 'Abrir la fuente · sec.gov' });
    expect(source.getAttribute('href')).toContain('sec.gov');
    fireEvent.click(screen.getByRole('button', { name: 'Lo he revisado, mantengo la tesis' }));
    expect(actOnTriggeredAlert).toHaveBeenCalledWith(9, 'acknowledge');
    expect((await screen.findByText('Decisión guardada.')).getAttribute('role')).toBe('status');
  });
  it('tesis viva: claim_supported sin alerta muestra cita exacta y abre la fuente', () => {
    const change = { ...mk(1), change_type: 'claim_supported', affected_claim_ids: [5], evidence: [{
      claim_id: 5, claim_statement: 'Services revenue will grow double digits', claim_status: 'supported',
      evidence_type: 'supports', quote: 'Services revenue grew 14% in the quarter.',
      source_url: 'https://www.sec.gov/Archives/edgar/data/1/0001/pool.htm', created_at: '2026-10-02T00:00:00Z',
    }] };
    render(<ChangesFeed alerts={[]} changes={[change]} reviews={[]} ticker="POOL" />);
    expect(screen.getByText(/Services revenue grew 14%/)).toBeTruthy();
    expect(screen.getByText(/Afirmación afectada: Services revenue will grow/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Abrir la fuente exacta' }).getAttribute('href')).toContain('sec.gov');
  });
  it('tesis viva: la tarjeta lleva importe, peso y fecha de la misma lectura que Cartera', () => {
    render(<ChangesFeed alerts={[]} changes={[mk(1)]} holding={{ status: 'held', value: 12345.67, currency: 'EUR', weightPercent: 12.5, asOf: '2026-10-01' }} reviews={[]} ticker="POOL" />);
    expect(screen.getByText(/En Cartera:.*12,5.*misma lectura que Cartera/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Ver en Cartera' }).getAttribute('href')).toBe('/portfolio');
  });
  it('tesis viva: sin posicion se dice, valor desconocido no se inventa y el error se declara', () => {
    const { rerender } = render(<ChangesFeed alerts={[]} changes={[mk(1)]} holding={{ status: 'not_held' }} reviews={[]} ticker="POOL" />);
    expect(screen.getByText('Sin posición en Cartera.')).toBeTruthy();
    rerender(<ChangesFeed alerts={[]} changes={[mk(1)]} holding={{ status: 'held', value: null, currency: 'EUR', weightPercent: null, asOf: null }} reviews={[]} ticker="POOL" />);
    expect(screen.getByText(/sin valor conocido/)).toBeTruthy();
    expect(screen.queryByText(/0,0.*peso/)).toBeNull();
    rerender(<ChangesFeed alerts={[]} changes={[mk(1)]} holding={{ status: 'error' }} reviews={[]} ticker="POOL" />);
    expect(screen.getByText(/No se pudo cargar tu posición/)).toBeTruthy();
  });
  it('fallo a mitad: lo ya decidido no se reintenta', async () => {
    actOnTriggeredAlert.mockClear();
    actOnTriggeredAlert
      .mockResolvedValueOnce({})
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValue({});
    const url = 'https://www.sec.gov/Archives/edgar/data/1/0001/pool-20251231.htm';
    const alerts = [9, 10].map((id) => ({
      id, review_id: null, severity: 'high', status: 'open',
      message: 'Salta un criterio de invalidación de la tesis',
      created_at: '2026-10-02T00:00:00Z', source_url: url,
    }));
    render(<ChangesFeed alerts={alerts} changes={[]} reviews={[]} ticker="POOL" />);
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar el aviso' }));
    expect(await screen.findByText(/No se pudo guardar tu decisión/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar el aviso' }));
    await waitFor(() => expect(actOnTriggeredAlert).toHaveBeenCalledTimes(3));
    // El reintento solo toca el aviso que fallo (10), no el ya cerrado (9).
    expect((actOnTriggeredAlert.mock.calls as unknown as [number][]).map((c) => c[0])).toEqual([9, 10, 10]);
  });
});

describe('ExpectationsList / DocumentsList', () => {
  const row = (id: number, year: number, pending: boolean): ExpectationRow => ({ id, year, metric: 'Ingresos', expected: '1B', actual: pending ? 'N/D' : '2B', status: pending ? 'Sin comparación: falta dato' : 'Cumplida', pending });
  it('las previsiones futuras van plegadas por año y no en la lista principal', () => {
    render(<ExpectationsList rows={[row(1, 2025, false), ...Array.from({ length: 12 }, (_, i) => row(10 + i, 2030, true))]} />);
    expect(screen.getByText(/Pendientes de vencimiento \(12\)/)).toBeTruthy();
    expect(screen.getByText('2030: 12')).toBeTruthy();
  });
  it('amplía las cinco fuentes principales, pagina de diez en diez y filtra toda la lista', () => {
    const docs = Array.from({ length: 25 }, (_, i) => ({ id: i, title: i === 3 ? 'Informe 10-K especial' : `Doc ${i}`, url: null, tier: 'Oficial', tierRank: 0, type: 'sec filing', published: '2026', publishedTs: null }));
    render(<DocumentsList documents={docs} />);
    expect(screen.getAllByText(/^(Doc|Informe)/)).toHaveLength(5);
    expect(screen.queryByRole('searchbox')).toBeNull();
    expect(screen.queryByRole('navigation')).toBeNull();
    const toggle = screen.getByRole('button', { name: 'Ver todos los documentos (25)' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Página 1 de 3')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled();
    expect(screen.getAllByText(/^(Doc|Informe)/)).toHaveLength(10);
    // Auditorías 9/10/11: «Siguiente» no avanzaba en Documentos (46 docs,
    // página 1 de 5). La lógica cliente ya era correcta en jsdom; este test
    // la fija para que una regresión no pase en silencio.
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(screen.getByText(/Página 2 de 3/)).toBeTruthy();
    expect(screen.getAllByText(/^(Doc|Informe)/)).toHaveLength(10);
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(screen.getByText(/Página 3 de 3/)).toBeTruthy();
    expect(screen.getAllByText(/^(Doc|Informe)/)).toHaveLength(5);
    expect(screen.getByRole('button', { name: 'Siguiente' })).toBeDisabled();
    const search = screen.getByRole('searchbox', { name: 'Buscar documentos' });
    fireEvent.change(search, { target: { value: ' ESPECIAL ' } });
    expect(screen.getAllByText(/^(Doc|Informe)/)).toHaveLength(1);
    expect(screen.getByText('Informe 10-K especial')).toBeVisible();
    expect(screen.queryByRole('navigation')).toBeNull();
    fireEvent.change(search, { target: { value: '' } });
    expect(screen.getByText('Página 1 de 3')).toBeVisible();
    expect(screen.getAllByText(/^(Doc|Informe)/)).toHaveLength(10);
  });

  it.each([5, 6, 10, 11])('separa el umbral de vista previa del de paginación con %i documentos', count => {
    const docs = Array.from({ length: count }, (_, id) => ({
      id, title: 'Doc ' + id, type: 'Informe', url: null, tier: 'Oficial', tierRank: 0, published: '2026', publishedTs: null,
    }));
    render(<DocumentsList documents={docs} />);
    expect(screen.getAllByText(/^Doc /)).toHaveLength(5);
    const toggle = screen.queryByRole('button', { name: /Ver todos los documentos/ });
    if (count === 5) {
      expect(toggle).toBeNull();
    } else {
      expect(toggle).toBeVisible();
      fireEvent.click(toggle!);
      expect(screen.getAllByText(/^Doc /)).toHaveLength(Math.min(10, count));
    }
    expect(Boolean(screen.queryByRole('searchbox'))).toBe(count > 10);
    expect(Boolean(screen.queryByRole('navigation'))).toBe(count > 10);
  });
});
