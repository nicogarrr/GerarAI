import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/components/forms/MutationForm', () => ({
  MutationForm: ({ children, className }: { children: React.ReactNode; className?: string }) => (
    <form className={className}>{children}</form>
  ),
}));
vi.mock('@/lib/actions/research-tools.actions', () => ({
  retryThesisKnowledgeSync: vi.fn(),
}));

import { ThesisSyncFailures } from '@/components/knowledge/ThesisSyncFailures';
import type { KnowledgeProcessingJob } from '@/lib/actions/research-tools.actions';
import type { TranslateFn } from '@/lib/i18n/translate';

const t = ((key: string, vars?: Record<string, unknown>) => {
  switch (key) {
    case 'knowledge.thesisSyncTitle':
      return 'Sincronizaciones de tesis fallidas';
    case 'knowledge.thesisSyncDescription':
      return 'La tesis se aprobó igual.';
    case 'knowledge.thesisSyncJob':
      return `Tesis ${vars?.ticker} v${vars?.version}`;
    case 'knowledge.thesisSyncError':
      return `Error: ${vars?.error}`;
    case 'knowledge.thesisSyncRetry':
      return 'Reintentar';
    case 'knowledge.thesisSyncRetried':
      return 'Sincronización reintentada';
    default:
      return key;
  }
}) as unknown as TranslateFn;

const job = (over: Partial<KnowledgeProcessingJob> = {}): KnowledgeProcessingJob => ({
  id: 7,
  job_type: 'thesis_knowledge_sync',
  entity_type: 'thesis_version',
  entity_id: 42,
  status: 'failed',
  progress_current: 0,
  progress_total: 0,
  result: { ticker: 'SAN.MC', thesis_version_id: 42, thesis_version: 2, published: true, document_id: null },
  error: 'RuntimeError',
  created_at: '2026-12-07T10:00:00Z',
  updated_at: '2026-12-07T10:00:00Z',
  ...over,
});

describe('ThesisSyncFailures', () => {
  it('sin fallidas no pinta nada', () => {
    const { container } = render(<ThesisSyncFailures jobs={[]} locale="es" t={t} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('lista la tesis, la fecha, el error y el botón de reintento', () => {
    render(<ThesisSyncFailures jobs={[job()]} locale="es" t={t} />);
    expect(screen.getByText('Sincronizaciones de tesis fallidas')).toBeInTheDocument();
    expect(screen.getByText('Tesis SAN.MC v2')).toBeInTheDocument();
    expect(screen.getByText(/Error: RuntimeError/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reintentar' })).toBeInTheDocument();
  });
});
