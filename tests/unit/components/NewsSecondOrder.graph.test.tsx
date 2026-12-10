import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, afterEach } from 'vitest';
vi.mock('next/link', () => ({ default: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a {...props}>{children}</a> }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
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
    expect(screen.getByText(/2\.9% · Class A Common Stock · filing 2026-11-16/)).toBeInTheDocument();
    expect(screen.getByText(/no acredita titularidad actual/)).toBeInTheDocument();
    const source = screen.getByRole('link', { name: '0001193125-26-463404' });
    expect(source).toHaveAttribute('href', 'https://sec.gov/Archives/edgar/data/1766502/000119312526463404/xslSCHEDULE_13G_X02/primary_doc.xml');
    expect(source).toHaveAttribute('target', '_blank');
    expect(screen.getByText('PEER CO')).toBeInTheDocument();
    // Fecha por salto, nunca la del primer salto aplicada a todo el camino.
    expect(screen.getByText(/Comparable seleccionado manualmente · 2024-01-05 → Relación inferida automáticamente/)).toBeInTheDocument();
  });

  it('renderiza el panel determinista sin esperar a la llamada LLM y luego actualiza', async () => {
    let resolveLlm: ((value: unknown) => void) | null = null;
    vi.stubGlobal('fetch', vi.fn(async (url: unknown) => {
      if (String(url).includes('llm=0')) return { ok: true, json: async () => PAYLOAD };
      return new Promise((resolve) => { resolveLlm = resolve; });
    }));
    render(<NewsSecondOrder eventId={1} summary="Segundo orden">{null}</NewsSecondOrder>);
    const details = document.querySelector('details')!;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    // El grafo (cero coste) ya se ve con la llamada LLM todavía pendiente.
    await waitFor(() => screen.getByText(/Participaciones declaradas en filings 13D\/G/));
    resolveLlm?.({ ok: true, json: async () => ({ ...PAYLOAD, mode: 'llm' }) });
    await waitFor(() => screen.getByText(/modelo/));
  });

  it('muestra la línea no_evidence cuando el grafo no conoce relaciones', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ status: 'sin_datos', mode: 'determinista', candidates: [], graph: { status: 'no_evidence', observed_filings: [], discovery_candidates: [] } }) })));
    render(<NewsSecondOrder eventId={3} summary="Segundo orden">{null}</NewsSecondOrder>);
    const d = document.querySelector('details')!;
    d.open = true;
    fireEvent(d, new Event('toggle'));
    await waitFor(() => screen.getByText(/Sin relaciones de grafo conocidas/));
  });

  it('sin sección de grafo cuando el payload no la trae', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ status: 'sin_datos', mode: 'determinista', candidates: [] }) })));
    render(<NewsSecondOrder eventId={2} summary="Segundo orden">{null}</NewsSecondOrder>);
    const d2 = document.querySelector('details')!; d2.open = true; fireEvent(d2, new Event('toggle'));
    await waitFor(() => screen.getByText(/Sin empresas del universo expuestas/));
    expect(screen.queryByText(/Participaciones declaradas/)).toBeNull();
    expect(screen.queryByText(/Candidatos por relación de grafo/)).toBeNull();
  });
});
