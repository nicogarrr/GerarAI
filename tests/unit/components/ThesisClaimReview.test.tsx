import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import {
  ClaimEvidenceList, reviewVersionGroup, VersionProofHeading, VersionProofLinks,
} from '@/components/research/ClaimEvidenceList';
import { getResearchThesisWorkspace, type ResearchClaimEvidence } from '@/lib/actions/research.actions';
import { createTranslator } from '@/lib/i18n/translate';
import { groupClaimsByVersion } from '@/lib/research/claim-groups';
import { collapseVersionHistory } from '@/lib/research/version-history';
import { PagedList } from '@/components/ui/pagination';

const { request } = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: request }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn() }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));

const es = createTranslator('es');
const fact = (id: number, patch: Partial<ResearchClaimEvidence> = {}) => ({
  id, claim_id: 45, document_id: 2, document_chunk_id: id + 50, source_tier: 'tier_1_regulatory',
  evidence_type: 'supports', source_url: null, confidence: '0.8300', summary: 'Interpretación ' + id,
  quote: 'Pasaje guardado ' + id, created_at: '2026-09-11T09:00:00Z', ...patch,
});
const items = [
  ...Array.from({ length: 5 }, (_, i) => fact(i + 1)),
  fact(6, { evidence_type: 'contradicts', quote: 'Revenue declined by 8%.', source_url: 'https://example.com/filing#segment' }),
  fact(7, { evidence_type: 'context', quote: null }),
];

describe('Afirmaciones de tesis: procedencia y contraste', () => {
  it('no esconde la sexta cita en contra y deja abrir todas las demás', () => {
    const { container } = render(<ClaimEvidenceList evidence={items} t={es} locale="es" />);
    const summary = container.querySelector('summary')!;
    expect(summary).toHaveTextContent(/En contra: 1/);
    fireEvent.click(summary);
    const first = screen.getAllByRole('listitem')[0];
    const row = within(first);
    expect(row.getByText('Contradice')).toBeTruthy();
    expect(row.getByText('Revenue declined by 8%.').tagName).toBe('BLOCKQUOTE');
    expect(row.getByText('Interpretación 6').closest('blockquote')).toBeNull();
    expect(first).toHaveTextContent(/Documento #2 · Fragmento #56/);
    expect(first).toHaveTextContent(/Registrada .*2026/);
    const link = row.getByRole('link');
    expect(link.getAttribute('href')).toBe('https://example.com/filing#segment');
    expect(link.getAttribute('target')).toBe('_blank');
    const more = screen.getByText('y 2 más');
    fireEvent.click(more);
    expect(more.closest('details')).toHaveAttribute('open');
    expect(container.querySelectorAll('blockquote')).toHaveLength(6);
    expect(screen.getByText('Aporta contexto')).toBeTruthy();
    expect(screen.getByText('Sin cita literal guardada')).toBeTruthy();
    expect(screen.getByText('Interpretación 7').closest('blockquote')).toBeNull();
    expect(items[0].id).toBe(1);
  });

  it('un extracto vacío no convierte el resumen en cita ni inventa un vínculo a Biblioteca', () => {
    const { container } = render(<ClaimEvidenceList
      evidence={[fact(12, { quote: '  ', evidence_type: 'other', source_url: 'not-an-absolute-url' })]}
      locale="en" t={createTranslator('en')} />);
    expect(container.querySelector('blockquote')).toBeNull();
    expect(screen.getByText('No saved quotation')).toBeTruthy();
    expect(screen.getByText('Relationship not specified')).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
    expect(container).not.toHaveTextContent('Supports');
  });
});

it('vuelve al mismo valor y versión aunque el historial agrupe dos cambios y la objeción sea la undécima afirmación', async () => {
  const versions = [5, 4, 3].map(version => ({
    id: version + 90, version, status: 'published', rating: 'hold', diff: { change_summary: 'Mismo cambio' },
  }));
  const common = { company_id: 7, thesis_version_id: 94, statement: 'Los ingresos siguen creciendo.' };
  const claims = [
    ...Array.from({ length: 10 }, (_, n) => ({ ...common, id: n + 1, evidence: [] })),
    { ...common, id: 45, evidence: [...items, fact(12, { claim_id: 101, quote: 'Pertenece a otra afirmación' })] },
    { ...common, id: 88, company_id: 8, evidence: [fact(8, { claim_id: 88, quote: 'Pertenece a otra empresa' })] },
    { ...common, id: 99, thesis_version_id: 95, evidence: [] },
  ];
  request.mockImplementation(async (path: string) => ({
    '/api/thesis/POOL/latest': versions[0],
    '/api/thesis/POOL/versions': versions,
    '/api/memory/claims?ticker=POOL&limit=100': claims,
    '/api/memory/thesis/POOL/sections': [],
    '/api/thesis/POOL/history': { count: 3, history: versions },
  })[path]);
  const data = await getResearchThesisWorkspace('pool');
  const grouped = groupClaimsByVersion(data.claims, data.history, es).map(group =>
    reviewVersionGroup(group, 7, data.historyDetail.history, es),
  );
  const [history] = collapseVersionHistory(data.historyDetail.history);
  expect(history).toHaveLength(3);
  const old = grouped.find(g => g.version?.id === 94)!;
  expect(old.claims).toHaveLength(11);
  const initial = window.location.href;
  window.history.replaceState(null, '', '/research/POOL?view=thesis');
  try {
    const { container } = render(<>
      <details open><summary id="thesis-history">Historial</summary>
        <VersionProofLinks versions={history} groups={grouped} ticker="POOL" t={es} />
      </details>
      <details>
        <VersionProofHeading group={old} ticker="POOL" t={es} />
        <PagedList label="Afirmaciones" pageSize={10} items={old.claims.map(claim => ({
          key: String(claim.id), node: <ClaimEvidenceList evidence={claim.evidence} t={es} locale="es" />,
        }))} />
      </details>
    </>);
    const jump = screen.getByRole('link', { name: /Ver pruebas de POOL · v4/ });
    expect(jump).toHaveTextContent('En contra: 1');
    expect(screen.queryByText(/Ver pruebas de POOL · v5/)).toBeNull();
    expect((jump as HTMLAnchorElement).href).toContain('/research/POOL?view=thesis#thesis-claims-94');
    const heading = container.querySelector('#thesis-claims-94')!;
    // jsdom no abre pestañas nuevas: se cancela solo la navegación nativa de Ctrl+clic.
    jump.addEventListener('click', event => event.preventDefault(), { once: true });
    fireEvent.click(jump, { ctrlKey: true });
    expect(heading.closest('details')).not.toHaveAttribute('open');
    fireEvent.click(jump);
    await waitFor(() => expect(window.location.hash).toBe('#thesis-claims-94'));
    expect(heading.closest('details')).toHaveAttribute('open');
    expect(document.activeElement).toBe(heading);
    expect(heading).toHaveTextContent('Tesis v4');
    expect(screen.getByText('Revenue declined by 8%.')).toBeTruthy();
    expect(container).not.toHaveTextContent(/Pertenece a otra/);
    const back = screen.getByRole('link', { name: 'Volver al historial de POOL · v4' });
    expect((back as HTMLAnchorElement).href).toContain('/research/POOL?view=thesis#thesis-history-94');
    fireEvent.click(back);
    await waitFor(() => expect(window.location.hash).toBe('#thesis-history-94'));
    expect(window.location.pathname + window.location.search).toBe('/research/POOL?view=thesis');
    expect(document.activeElement).toBe(jump);
    expect(request).toHaveBeenCalledTimes(5);
  } finally {
    window.history.replaceState(null, '', initial);
  }
});
