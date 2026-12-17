import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import CommunityHubPage from '@/app/(root)/comunidad/page';
import ForumPage from '@/app/(root)/research/[ticker]/foro/page';

const { request, watchlist, alerts } = vi.hoisted(() => ({
  request: vi.fn(), watchlist: vi.fn(), alerts: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest: request, jsonBody: JSON.stringify }));
vi.mock('next/headers', () => ({
  headers: async () => new Headers(), cookies: async () => ({ get: () => undefined }),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/auth/require-user', () => ({
  requireAuthenticatedUser: async () => ({ id: 'lector', username: 'inversor' }),
}));
vi.mock('@/lib/actions/username.actions', () => ({}));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistState: watchlist }));
vi.mock('@/lib/actions/alerts.actions', () => ({ getUserAlertsResult: alerts }));
vi.mock('@/lib/actions/research-tools.actions', () => ({ getCommunityTheses: async () => ({ items: [], total: 0 }) }));
vi.mock('@/lib/actions/thesis-social.actions', () => ({ getThesisSocialOverview: async () => null }));
vi.mock('@/lib/actions/portfolio.actions', () => ({}));
vi.mock('@/components/research/CommunityHubJump', () => ({ CommunityHubJump: () => null }));
vi.mock('@/components/research/CommunityTheses', () => ({ CommunityTheses: () => null }));
vi.mock('@/components/research/ThesisSocialInbox', () => ({ ThesisSocialInbox: () => null }));
vi.mock('@/components/research/SharedListsPanel', () => ({ SharedListsPanel: () => null }));
vi.mock('@/components/research/InvestorProfilePanel', () => ({ InvestorDiscoverPanel: () => null }));
vi.mock('@/components/forms/MutationForm', () => ({ MutationForm: () => null }));
vi.mock('@/components/settings/UsernameForm', () => ({ default: () => null }));
vi.mock('@/components/ui/experience-mode', () => ({ PlainSummary: () => null }));
vi.mock('@/components/layout/HubChildren', () => ({ HubChildren: () => null }));

const selected = {
  id: 8, author: 'norte', body: '¿Qué explica la caída del margen?', created_at: '2026-10-10T10:00:00Z',
  evidence_url: 'https://example.org/cuentas', thesis_version: 3, replies: 1, hidden: false,
};
const newer = { id: 19, author: 'sur', body: 'Otro comentario', created_at: '2026-11-18T10:00:00Z' };
const feed = { ticker: 'NVDA', posts: [newer], next_before: 19, parent: null };
const openForum = async (comentario: string | string[]) => render(await ForumPage({
  params: Promise.resolve({ ticker: 'NVDA' }), searchParams: Promise.resolve({ comentario }),
}));

beforeEach(() => {
  request.mockReset();
  watchlist.mockReset().mockResolvedValue({ items: [{ symbol: 'MSFT' }], unavailable: false });
  alerts.mockReset().mockResolvedValue({ ok: true, alerts: [] });
});

it('abre cada comentario de Descubrir y de las seguidas sin cambiar el destino de las tarjetas de empresa', async () => {
  request.mockResolvedValueOnce({
    followed: [], active: [{ ticker: 'NVDA', posts_30d: 2, authors_30d: 2 }],
    recent: [{ ...selected, ticker: 'NVDA' }, { ...newer, ticker: 'NVDA' }],
    followed_recent: [{ ...selected, ticker: 'MSFT', id: 20, body: 'Respuesta en MSFT', is_reply: true }],
    me: { points: 0, posts: 0 }, leaders: [],
  });
  render(await CommunityHubPage({ searchParams: Promise.resolve({}) }));
  expect(screen.getByText(selected.body).closest('a')).toHaveAttribute('href', '/research/NVDA/foro?comentario=8');
  expect(screen.getByText(newer.body).closest('a')).toHaveAttribute('href', '/research/NVDA/foro?comentario=19');
  expect(screen.getByText('Respuesta en MSFT').closest('a')).toHaveAttribute('href', '/research/MSFT/foro?comentario=20');
  expect(screen.getByTestId('community-watchlist-forum-link')).toHaveAttribute('href', '/research/MSFT/foro');
});

it('centra el mensaje exacto y su evidencia, sin iniciar una respuesta ni pedir otra página', async () => {
  request.mockResolvedValueOnce({ ...feed, posts: [newer, selected], next_before: 8 });
  await openForum('8');
  const current = screen.getByRole('region', { name: 'Comentario de @norte' });
  expect(current).toHaveAttribute('aria-current', 'true');
  expect(current).toHaveFocus();
  expect(within(current).getByRole('link', { name: 'Evidencia' })).toHaveAttribute('href', selected.evidence_url);
  expect(screen.getByText('Tesis v3').closest('a')).toBeNull();
  expect(screen.getAllByText(selected.body)).toHaveLength(1);
  expect(screen.getByRole('button', { name: 'Publicar' })).toBeDisabled();
  expect(request).toHaveBeenCalledTimes(1);
});

it('recupera un comentario desplazado sin saltarse la página normal ni duplicarlo al paginar', async () => {
  const older = { ...newer, id: 7, body: 'Comentario anterior' };
  request.mockResolvedValueOnce(feed)
    .mockResolvedValueOnce({ ...feed, posts: [selected, older], next_before: null })
    .mockResolvedValueOnce({ ...feed, posts: [selected, older], next_before: null });
  await openForum('8');
  expect(request).toHaveBeenNthCalledWith(2, '/api/discussion/NVDA/posts?before=9', expect.anything());
  expect(screen.getByText(selected.body)).toBeVisible();
  expect(screen.getByText(newer.body)).toBeVisible();
  expect(screen.queryByText(older.body)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Ver comentarios anteriores' }));
  expect(await screen.findByText(older.body)).toBeVisible();
  expect(request).toHaveBeenNthCalledWith(3, '/api/discussion/NVDA/posts?before=19', expect.anything());
  expect(screen.getAllByText(selected.body)).toHaveLength(1);
});

it('un comentario retirado no se sustituye por otro ni por una respuesta del agregador', async () => {
  request.mockResolvedValueOnce(feed).mockResolvedValueOnce({ ...feed, posts: [{ ...newer, id: 7 }], next_before: null });
  await openForum('8');
  expect(screen.getByText('El comentario original ya no está disponible.')).toBeVisible();
  expect(screen.getByText(newer.body).closest('[aria-current="true"]')).toBeNull();
  expect(screen.queryByRole('link', { name: 'Evidencia' })).toBeNull();
});

it('un fallo de red al localizar el comentario no se confunde con una retirada y permite reintentar', async () => {
  request.mockResolvedValueOnce(feed).mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({ ...feed, posts: [newer, selected], next_before: 8 });
  await openForum('8');
  expect(screen.getByRole('alert')).toHaveTextContent('No hemos podido conectar');
  expect(screen.queryByText('El comentario original ya no está disponible.')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
  await waitFor(() => expect(screen.getByRole('region', { name: 'Comentario de @norte' })).toHaveFocus());
});

it.each(['0', '-1', '8.0', '8e0', '2147483648', 'x8', ['8', '19']].map(value => ({ value })))('ignora un identificador ambiguo: $value', async ({ value }) => {
  request.mockResolvedValueOnce({ ...feed, posts: [newer, selected], next_before: 8 });
  await openForum(value);
  expect(screen.getByText(selected.body).closest('[aria-current="true"]')).toBeNull();
  expect(request).toHaveBeenCalledTimes(1);
});

it('conserva el padre de una respuesta sin cambiar el destino del borrador al seguir el enlace', async () => {
  const reply = { ...selected, is_reply: true, reply_to: { id: 4, author: 'oeste', body: '¿Qué ha cambiado?' } };
  request.mockResolvedValueOnce({ ...feed, posts: [reply], next_before: null });
  await openForum('8');
  expect(screen.getByText('¿Qué ha cambiado?', { exact: false }).closest('blockquote')).toHaveTextContent('@oeste');
  expect(screen.getByRole('button', { name: 'Publicar' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Responder' }));
  expect(screen.getByRole('textbox', { name: 'Comentario sobre NVDA' })).toHaveFocus();
  expect(screen.getByRole('button', { name: 'Publicar respuesta' })).toBeDisabled();
  expect(request).toHaveBeenCalledTimes(1);
});

it('si el comentario se retira al paginar, la copia adelantada también desaparece', async () => {
  request.mockResolvedValueOnce(feed)
    .mockResolvedValueOnce({ ...feed, posts: [selected], next_before: null })
    .mockResolvedValueOnce({ ...feed, posts: [{ ...newer, id: 18, body: 'Página intermedia' }], next_before: 18 })
    .mockResolvedValueOnce({ ...feed, posts: [], next_before: null });
  await openForum('8');
  fireEvent.click(screen.getByRole('button', { name: 'Ver comentarios anteriores' }));
  await screen.findByText('Página intermedia');
  expect(screen.getByText(selected.body)).toBeVisible();
  fireEvent.click(await screen.findByRole('button', { name: 'Ver comentarios anteriores' }));
  expect(await screen.findByText('El comentario original ya no está disponible.')).toBeVisible();
  expect(screen.queryByText(selected.body)).toBeNull();
});

const tracked = { ...newer, ticker: 'MSFT' };
const hub = {
  followed: [{ ticker: 'MSFT', posts_30d: 2, posts_total: 3 }],
  recent: [tracked], followed_recent: [tracked],
  active: [{ ticker: 'MSFT', posts_30d: 2, authors_30d: 2 }],
  me: { points: 0, posts: 0 }, leaders: [],
};
const openHub = async () => render(await CommunityHubPage({ searchParams: Promise.resolve({}) }));

it.each(['', '~parked-fixture'])('el hub separa el ticker de la fecha una sola vez si no hay autor (%s)', async (author) => {
  request.mockResolvedValueOnce({ ...hub, recent: [{ ...tracked, author }], followed_recent: [] });
  await openHub();
  const link = screen.getByText(tracked.body).closest('a')!;
  const time = link.querySelector('time')!;
  expect(time).toHaveAttribute('datetime', tracked.created_at);
  expect(time.parentElement?.textContent).toBe(`MSFT · ${time.textContent}`);
  expect(link).not.toHaveTextContent(/@|~parked-fixture/);
});

it('si no se pueden leer las alertas no indica que falte una ni induce a crearla', async () => {
  request.mockResolvedValueOnce(hub);
  alerts.mockResolvedValueOnce({ ok: false, cause: 'offline' });
  await openHub();
  expect(screen.getByText('No hemos podido cargar tus alertas ahora mismo.')).toBeVisible();
  expect(screen.queryByText('Sin alerta: crear una')).toBeNull();
  expect(screen.queryByText('Con alerta activa')).toBeNull();
  expect(screen.getByRole('link', { name: 'Gestionar mis alertas' })).toHaveAttribute('href', '/alerts');
  expect(screen.getByTestId('community-watchlist-forum-link')).toHaveAttribute('href', '/research/MSFT/foro');
});

it.each([true, false])('mantiene el estado real de la regla cuando sí se ha leído (activa: %s)', async (isActive) => {
  request.mockResolvedValueOnce(hub);
  alerts.mockResolvedValueOnce({ ok: true, alerts: [{ symbol: 'msft', isActive }] });
  await openHub();
  expect(screen.getByRole('link', { name: isActive ? 'Con alerta activa' : 'Sin alerta: crear una' })).toBeVisible();
});

it('una copia antigua no determina qué debates son de seguidas ni qué alertas faltan', async () => {
  request.mockResolvedValueOnce({ ...hub, recent: [tracked, { ...selected, ticker: 'NVDA' }] });
  watchlist.mockResolvedValueOnce({ items: [{ symbol: 'MSFT' }], unavailable: true, stale: true });
  await openHub();
  expect(request).toHaveBeenCalledExactlyOnceWith('/api/discussion/hub', expect.anything());
  expect(screen.getByTestId('community-watchlist-unavailable-collapsed')).toBeVisible();
  expect(screen.queryByText(/fuera de tus seguidas/)).toBeNull();
  expect(screen.queryByText(/Últimos comentarios en tus seguidas/)).toBeNull();
  expect(screen.queryByText(/sin regla de alerta activa/)).toBeNull();
  expect(screen.getByText(selected.body)).toBeVisible();
  expect(screen.getAllByText(newer.body)).toHaveLength(1);
});

it('la empresa 51 sigue siendo de la lista aunque el agregado solo admita 50 símbolos', async () => {
  const first50 = Array.from({ length: 50 }, (_, index) => ({ symbol: 'T' + index }));
  watchlist.mockResolvedValueOnce({ items: [...first50, { symbol: 'msft' }], unavailable: false });
  request.mockResolvedValueOnce({
    ...hub, followed: [], followed_recent: [], recent: [tracked, { ...selected, ticker: 'NVDA' }],
  });
  await openHub();
  expect(request).toHaveBeenCalledTimes(1);
  const tickers = new URL(request.mock.calls[0][0], 'https://example.org').searchParams.get('tickers');
  expect(tickers?.split(',')).toEqual(first50.map(item => item.symbol));
  expect(screen.getByTestId('community-watchlist-truncated')).toBeVisible();
  const following = within(screen.getByRole('region', { name: 'Últimos comentarios en tus seguidas' }));
  expect(following.getByText(newer.body).closest('a')).toHaveAttribute('href', '/research/MSFT/foro?comentario=19');
  const discovery = within(screen.getByRole('region', { name: 'Descubrir debates' }));
  expect(discovery.getByText(selected.body)).toBeVisible();
  expect(discovery.queryByText(newer.body)).toBeNull();
});

it('no declara vacía la comunidad si una seguida tiene actividad histórica, sin duplicar la cita', async () => {
  request.mockResolvedValueOnce({ ...hub, active: [], followed: [{ ticker: 'MSFT', posts_30d: 0, posts_total: 1 }] });
  await openHub();
  expect(screen.getAllByText(newer.body)).toHaveLength(1);
  expect(screen.queryByText(/Todavía no hay debate/)).toBeNull();
  expect(screen.queryByText(/Ver tus foros sin debate todavía/)).toBeNull();
});

it('si falla el agregado no describe los foros como vacíos y conserva el enlace directo', async () => {
  request.mockRejectedValueOnce(new Error('offline'));
  await openHub();
  expect(screen.queryByText(/Ver tus foros sin debate todavía/)).toBeNull();
  expect(screen.getByTestId('community-watchlist-forum-link')).toHaveAttribute('href', '/research/MSFT/foro');
});

it('desde el foro prepara el símbolo de la empresa para revisarlo sin crear un seguimiento', async () => {
  request.mockResolvedValueOnce({ ...feed, ticker: 'BRK.B' });
  render(await ForumPage({
    params: Promise.resolve({ ticker: 'BRK-B' }), searchParams: Promise.resolve({}),
  }));

  const link = screen.getByRole('link', { name: 'Watchlist: BRK.B' });
  expect(link).toHaveAttribute('href', '/watchlist?anadir=1&simbolo=BRK.B');
  expect(link).toHaveClass('min-h-11');
  expect(watchlist).not.toHaveBeenCalled();
  expect(request).toHaveBeenCalledTimes(1);
});

it('si no se pudo abrir la empresa no propone seguir un símbolo sin verificar', async () => {
  request.mockRejectedValueOnce(new Error('offline'));
  render(await ForumPage({
    params: Promise.resolve({ ticker: 'NVDA' }), searchParams: Promise.resolve({}),
  }));
  expect(screen.queryByRole('link', { name: /Watchlist/i })).toBeNull();
  expect(watchlist).not.toHaveBeenCalled();
});
