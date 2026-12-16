import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import InvestorProfilePage from '@/app/(root)/comunidad/inversor/[username]/page';

const { refresh } = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({}) }));
vi.mock('@/lib/auth/research-identity', () => ({
  normalizeResearchBody: async () => ({}), researchIdentityHeaders: async () => ({}),
}));
vi.mock('@/lib/i18n/server', () => ({
  getT: async () => (key: string) => key,
  getLocale: async () => 'es',
  getFormat: async () => ({ formatNumber: String, formatUserDateTime: String }),
}));
vi.mock('@/components/ui/page-header', () => ({ PageHeader: ({ title }: { title: string }) => <h1>{title}</h1> }));
vi.mock('@/components/research/InvestorProfilePanel', () => ({
  InvestorProfileActions: () => <button>Follow</button>,
}));

const request = vi.fn<typeof fetch>();
const readPage = () => InvestorProfilePage({ params: Promise.resolve({ username: 'Ana' }) });
const valid = {
  username: 'ana', mine: false, bio: '', following: false, followers: 1, following_count: 2,
  portfolio_public: false, portfolio: null, lists: [], theses: [], updated_at: '2026-01-15T00:00:00Z',
};

beforeEach(() => {
  request.mockReset();
  refresh.mockReset();
  vi.stubGlobal('fetch', request);
});
afterEach(() => { vi.unstubAllGlobals(); });

it.each([404, 403])('no diferencia un perfil privado de uno inexistente (%i)', async (status) => {
  request.mockResolvedValueOnce(Response.json({ detail: 'interno' }, { status }));
  render(await readPage());
  expect(screen.getByRole('status')).toHaveTextContent('research.investorProfile.notFound');
  expect(screen.queryByRole('button')).toBeNull();
  expect(screen.queryByText(/interno/)).toBeNull();
  expect(screen.getByRole('link')).toHaveAttribute('href', '/comunidad');
});

it.each(['timeout', '503', 'json'])('el fallo %s no decide la privacidad; permite recuperar el mismo destino', async (failure) => {
  if (failure === 'timeout') request.mockRejectedValueOnce(new DOMException('interno', 'TimeoutError'));
  else if (failure === '503') request.mockResolvedValueOnce(Response.json({ detail: 'interno' }, { status: 503 }));
  else request.mockResolvedValueOnce(new Response('no es json'));
  request.mockResolvedValueOnce(Response.json(valid));

  const page = render(await readPage());
  expect(screen.getByRole('status')).toHaveTextContent('research.investorProfile.unavailable');
  expect(screen.queryByText(/interno/)).toBeNull();
  expect(screen.getByRole('link')).toHaveAttribute('href', '/comunidad');
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
  expect(refresh).toHaveBeenCalledTimes(1);
  page.rerender(await readPage());
  expect(screen.getByRole('heading', { name: '@ana' })).toBeVisible();
  expect(screen.getByRole('button', { name: 'Follow' })).toBeEnabled();
  expect(request).toHaveBeenCalledTimes(2);
  for (const [url, options] of request.mock.calls) {
    expect(new URL(String(url)).pathname).toBe('/api/community/profiles/ana');
    expect(options?.method ?? 'GET').toBe('GET');
  }
});

it.each([
  null, { profiles: [] }, { ...valid, username: 'otro' }, { ...valid, theses: [null] },
  { ...valid, lists: [{ title: 'rota', items: null }] },
  { ...valid, portfolio_public: true, portfolio: null },
  { ...valid, portfolio_public: true, portfolio: {
    items: [{ symbol: 'NVDA', weight_pct: 10 }], weights_unavailable_reason: 'mixed_valuation_bases',
  } },
  { ...valid, portfolio: { items: [{ symbol: 'NVDA', weight_pct: 10 }], note: '' } },
])('no pinta otra identidad, una cartera no autorizada ni una ficha incompleta (caso %#)', async (payload) => {
  request.mockResolvedValueOnce(Response.json(payload));
  render(await readPage());
  expect(screen.getByRole('status')).toHaveTextContent('research.investorProfile.unavailable');
  expect(screen.queryByText(/NVDA|@otro/)).toBeNull();
  expect(screen.queryByRole('button', { name: 'Follow' })).toBeNull();
});

it('mantiene una cartera autorizada y el destino de su ficha', async () => {
  request.mockResolvedValueOnce(Response.json({
    ...valid, portfolio_public: true,
    portfolio: { items: [{ symbol: 'NVDA', company: null, weight_pct: 10 }], note: '' },
  }));
  render(await readPage());
  expect(screen.getByRole('link', { name: /NVDA/ })).toHaveAttribute('href', '/research/NVDA');
});

it('no sustituye la ficha por el directorio reservado de seguidos', async () => {
  render(await InvestorProfilePage({ params: Promise.resolve({ username: 'following' }) }));
  expect(screen.getByRole('status')).toHaveTextContent('research.investorProfile.notFound');
  expect(request).not.toHaveBeenCalled();
});

it('si caduca la sesión no afirma que el autor cerró el perfil', async () => {
  request.mockResolvedValueOnce(Response.json({ detail: 'interno' }, { status: 401 }));
  render(await readPage());
  expect(screen.getByRole('status')).toHaveTextContent('ui.thesisCommunity.signIn');
  expect(screen.queryByText(/interno/)).toBeNull();
});

it('mantiene el motivo de bases distintas y no presenta los pesos como una cartera vacía', async () => {
  request.mockResolvedValueOnce(Response.json({
    ...valid, portfolio_public: true,
    portfolio: { items: [], note: '', weights_unavailable_reason: 'mixed_valuation_bases' },
  }));
  render(await readPage());
  expect(screen.getByText('research.investorProfile.portfolioMixedBases')).toBeVisible();
  expect(screen.queryByText('research.investorProfile.portfolioEmpty')).toBeNull();
});
