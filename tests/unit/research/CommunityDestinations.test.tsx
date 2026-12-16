import { render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import InvestorProfilePage from '@/app/(root)/comunidad/inversor/[username]/page';
import ModerationPage from '@/app/(root)/moderacion/page';

const { review, uploaded } = vi.hoisted(() => ({ review: vi.fn(), uploaded: vi.fn() }));
vi.mock('@/lib/actions/community-comment-review.actions', () => ({ getUploadedCommentReview: uploaded }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn() }));
vi.mock('@/components/ui/page-header', () => ({ PageHeader: () => null }));
vi.mock('@/components/ui/info-tip', () => ({ InfoTip: () => null }));
vi.mock('@/components/research/ThesisModerationQueue', () => ({ ThesisModerationQueue: () => null }));
vi.mock('@/lib/i18n/metadata', () => ({ i18nPageMetadata: vi.fn() }));
vi.mock('@/lib/actions/company-forum.actions', () => ({ getForumReview: vi.fn() }));
vi.mock('@/lib/actions/thesis-community.actions', () => ({
  getCommentReviewQueue: review,
}));
vi.mock('@/lib/i18n/server', () => ({
  getT: async () => (key: string, args?: { ticker: string; version: number }) =>
    key === 'research.investorProfile.thesisVersion' ? `${args?.ticker} v${args?.version}` : key,
  getFormat: async () => ({ formatNumber: String, formatUserDateTime: String }),
}));
vi.mock('@/components/research/InvestorProfilePanel', () => ({
  InvestorProfileActions: () => null,
}));
vi.mock('@/lib/actions/investor-profile.actions', () => ({
  getInvestorProfile: async () => ({
    ok: true, data: {
      username: 'inversora', mine: false, portfolio: null, lists: [],
      theses: [{ ticker: 'NVDA', version: 3, updated_at: '2026-10-12' }],
    },
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  review.mockResolvedValue({ ok: false, message: 'Sin permiso' });
});

it('CT-21: la vista sin permiso conserva un destino enfocable para Saltar al contenido', async () => {
  render(await ModerationPage());
  const main = screen.getByRole('main');
  expect(main).toHaveAttribute('id', 'content');
  expect(main).toHaveAttribute('tabindex', '-1');
  main.focus();
  expect(main).toHaveFocus();
  expect(screen.getByRole('alert')).toHaveTextContent('Sin permiso');
  expect(uploaded).not.toHaveBeenCalled();
});

it('CT-13: la versión del autor no enlaza a la tesis actual del visitante', async () => {
  render(await InvestorProfilePage({ params: Promise.resolve({ username: 'inversora' }) }));
  const section = within(screen.getByRole('region', { name: 'research.investorProfile.thesesTitle' }));
  expect(section.getByText('NVDA v3').closest('a')).toBeNull();
  expect(section.getByRole('link', { name: /research.forum.hubOpenCompany/ }))
    .toHaveAttribute('href', '/research/NVDA');
});

it('CT-12: carga la cola de tesis subidas solo tras la comprobación de propietario', async () => {
  review.mockResolvedValue({ ok: true, data: [] });
  uploaded.mockResolvedValue({ ok: true, data: {
    items: [{ id: 256, publication_id: 8, body: 'En revisión', status: 'visible', reports: { spam: 1 }, created_at: '2026-01-15T12:00:00Z' }],
    next_after_id: null,
  } });
  render(await ModerationPage());
  expect(uploaded).toHaveBeenCalledTimes(1);
  expect(screen.getByText('En revisión')).toBeInTheDocument();
});
