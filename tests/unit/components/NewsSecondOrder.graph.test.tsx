import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, afterEach } from 'vitest';
vi.mock('next/link', () => ({ default: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a {...props}>{children}</a> }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
import { NewsSecondOrder } from '@/components/research/NewsSecondOrder';

const PAYLOAD = {
  status: 'hipótesis_no_verificadas',
  mode: 'determinista',
  candidates: [],
  graph: {
    status: 'ok',
    observed_filings: [
      {
        company_id: 7, node_key: 'company:7', label: 'CANADA PENSION PLAN INVESTMENT BOARD',
        hypothesis: 'candidate_by_graph_relationship',
        path: [{
          edge_type: 'owns_stake', classification: 'observed_filing',
          stakes: [{
            accession_number: '0001193125-26-463404', percent_of_class: 2.9,
            aggregate_shares: 6439606, filing_date: '2026-11-16', report_date: null,
            securities_class_title: 'Class A Common Stock',
            source_url: 'https://sec.gov/Archives/edgar/data/1766502/000119312526463404/xslSCHEDULE_13G_X02/primary_doc.xml',
          }],
        }],
      },
    ],
    discovery_candidates: [
      {
        company_id: 9, node_key: 'company:9', label: 'PEER CO',
        hypothesis: 'candidate_by_graph_relationship',
        path: [
          { edge_type: 'peer_of', classification: 'discovery', provenance: 'manual', date: '2024-01-05' },
          { edge_type: 'peer_of', classification: 'discovery', provenance: 'automatic' },
        ],
      },
    ],
  },
};

describe('NewsSecondOrder: sección de grafo (observado vs descubrimiento)', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it('muestra filings observados y candidatos de descubrimiento separados', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => PAYLOAD })));
    render(<NewsSecondOrder eventId={1} summary="Segundo orden">{null}</NewsSecondOrder>);
    const details = document.querySelector('details')!;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    await waitFor(() => screen.getByText(/Participaciones declaradas en filings 13D\/G/));
    expect(screen.getByText(/Participaciones declaradas en filings 13D\/G \(SEC\) \(1\)/)).toBeInTheDocument();
    expect(screen.getByText(/Candidatos por relación de grafo \(descubrimiento, no evidencia\) \(1\)/)).toBeInTheDocument();
    expect(screen.getByText(/Descubrimiento por grafo: posibilidades, no beneficiarios confirmados/)).toBeInTheDocument();
    expect(screen.getByText('CANADA PENSION PLAN INVESTMENT BOARD')).toBeInTheDocument();
    expect(screen.getByText(/2,90 % · Class A Common Stock · filing 16 nov 2026/)).toBeInTheDocument();
    expect(screen.getByText(/no acredita titularidad actual/)).toBeInTheDocument();
    const source = screen.getByRole('link', { name: '0001193125-26-463404' });
    expect(source).toHaveAttribute('href', 'https://sec.gov/Archives/edgar/data/1766502/000119312526463404/xslSCHEDULE_13G_X02/primary_doc.xml');
    expect(source).toHaveAttribute('target', '_blank');
    expect(screen.getByText('PEER CO')).toBeInTheDocument();
    // Fecha por salto, nunca la del primer salto aplicada a todo el camino.
    expect(screen.getByText(/Comparable seleccionado manualmente · 5 ene 2024 → Relación inferida automáticamente/)).toBeInTheDocument();
  });

  it('con ticker el nombre enlaza a la ficha; sin ticker queda como texto (nunca se inventa)', async () => {
    const withTickers = {
      ...PAYLOAD,
      graph: {
        ...PAYLOAD.graph,
        observed_filings: [{ ...PAYLOAD.graph.observed_filings[0], ticker: 'CPPIB' }],
        discovery_candidates: [{ ...PAYLOAD.graph.discovery_candidates[0], ticker: 'PEER' }],
      },
    };
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => withTickers })));
    const { unmount } = render(<NewsSecondOrder eventId={1} summary="Segundo orden">{null}</NewsSecondOrder>);
    const details = document.querySelector('details')!;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    await waitFor(() => screen.getByText(/Participaciones declaradas en filings 13D\/G/));
    expect(screen.getByRole('link', { name: 'CANADA PENSION PLAN INVESTMENT BOARD' })).toHaveAttribute('href', '/research/CPPIB');
    expect(screen.getByRole('link', { name: 'PEER CO' })).toHaveAttribute('href', '/research/PEER');
    for (const name of ['CANADA PENSION PLAN INVESTMENT BOARD', 'PEER CO', '0001193125-26-463404']) {
      expect(screen.getByRole('link', { name })).toHaveClass('underline', 'min-h-11', 'min-w-11');
    }
    unmount();

    // Sin ticker en el contrato: el nombre sigue visible como texto, sin enlace.
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => PAYLOAD })));
    render(<NewsSecondOrder eventId={2} summary="Segundo orden">{null}</NewsSecondOrder>);
    const details2 = document.querySelector('details')!;
    details2.open = true;
    fireEvent(details2, new Event('toggle'));
    await waitFor(() => screen.getByText(/Participaciones declaradas en filings 13D\/G/));
    expect(screen.getByText('PEER CO')).not.toHaveClass('underline');
    expect(screen.queryByRole('link', { name: 'PEER CO' })).not.toBeInTheDocument();
  });

  it('no llama al modelo al abrir; la petición LLM es una acción explícita del usuario', async () => {
    const calls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: unknown) => {
      calls.push(String(url));
      return { ok: true, json: async () => (String(url).includes('llm=0') ? PAYLOAD : { ...PAYLOAD, mode: 'llm' }) };
    }));
    render(<NewsSecondOrder eventId={1} summary="Segundo orden">{null}</NewsSecondOrder>);
    const details = document.querySelector('details')!;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    // Al abrir solo se pide el camino determinista (coste cero).
    await waitFor(() => screen.getByText(/Participaciones declaradas en filings 13D\/G/));
    expect(calls).toEqual([expect.stringContaining('llm=0')]);
    expect(screen.getByText(/reglas/)).toBeInTheDocument();
    // La petición LLM solo ocurre si el usuario la dispara explícitamente.
    fireEvent.click(screen.getByRole('button', { name: /Análisis con IA/ }));
    await waitFor(() => screen.getByText(/modelo/));
    expect(calls.some((u) => !u.includes('llm=0'))).toBe(true);
  });

  it('si la petición LLM explícita falla, el panel determinista permanece', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: unknown) => {
      if (String(url).includes('llm=0')) return { ok: true, json: async () => PAYLOAD };
      return { ok: false, json: async () => null };
    }));
    render(<NewsSecondOrder eventId={1} summary="Segundo orden">{null}</NewsSecondOrder>);
    const details = document.querySelector('details')!;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    await waitFor(() => screen.getByText(/Participaciones declaradas en filings 13D\/G/));
    fireEvent.click(screen.getByRole('button', { name: /Análisis con IA/ }));
    await waitFor(() => screen.getByText(/El análisis con IA ha fallado/));
    expect(screen.queryByText(/No disponible ahora/)).not.toBeInTheDocument();
    expect(screen.getByText(/Participaciones declaradas en filings 13D\/G/)).toBeInTheDocument();
  });

  it('muestra la línea no_evidence cuando el grafo no conoce relaciones', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ status: 'sin_datos', mode: 'determinista', candidates: [], graph: { status: 'no_evidence', observed_filings: [], discovery_candidates: [] } }) })));
    render(<NewsSecondOrder eventId={3} summary="Segundo orden">{null}</NewsSecondOrder>);
    const d = document.querySelector('details')!;
    d.open = true;
    fireEvent(d, new Event('toggle'));
    await waitFor(() => screen.getByText(/Sin relaciones de grafo conocidas/));
    // La acción LLM explícita también está disponible sin hipótesis por reglas.
    expect(screen.getByRole('button', { name: /Análisis con IA/ })).toBeInTheDocument();
    // El estado sin hipótesis lo atribuye a las reglas, sin contradecir el filing.
    expect(screen.getByText(/Sin hipótesis por reglas/)).toBeInTheDocument();
  });

  it('sin sección de grafo cuando el payload no la trae', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ status: 'sin_datos', mode: 'determinista', candidates: [] }) })));
    render(<NewsSecondOrder eventId={2} summary="Segundo orden">{null}</NewsSecondOrder>);
    const d2 = document.querySelector('details')!; d2.open = true; fireEvent(d2, new Event('toggle'));
    await waitFor(() => screen.getByText(/Sin hipótesis por reglas para esta noticia/));
    expect(screen.queryByText(/Participaciones declaradas/)).toBeNull();
    expect(screen.queryByText(/Candidatos por relación de grafo/)).toBeNull();
  });
});

it('keeps the accession number visible without linking a non-web filing URL', async () => {
    const payload = structuredClone(PAYLOAD);
    payload.graph.observed_filings[0].path[0].stakes[0].source_url = 'ftp://example.test/filing';
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => payload })));
    try {
      render(<NewsSecondOrder eventId={72} summary="Segundo orden">{null}</NewsSecondOrder>);
      const details = document.querySelector('details')!;
      details.open = true;
      fireEvent(details, new Event('toggle'));
      expect(await screen.findByText('0001193125-26-463404')).toBeVisible();
      expect(screen.queryByRole('link', { name: '0001193125-26-463404' })).not.toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
});
