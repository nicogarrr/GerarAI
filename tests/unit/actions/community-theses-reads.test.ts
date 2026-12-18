import { beforeEach, expect, it, vi } from 'vitest';

import { getCommunityTheses, getCommunityThesisComments } from '@/lib/actions/community-theses.actions';
import { getCommunityTheses as getLibraryTheses } from '@/lib/actions/research-tools.actions';

const { request } = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: request, jsonBody: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn() }));
vi.mock('@/lib/i18n/translate', () => ({ createTranslator: vi.fn() }));
vi.mock('@/lib/research/backend-error-locale', () => ({ backendMessageForRequest: vi.fn(), requestLocale: vi.fn() }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));

beforeEach(() => {
  request.mockReset();
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

const emptyPage = { items: [], total: 0, offset: 0, hasMore: false, nextOffset: null };

it.each([
  { name: 'feed', load: () => getCommunityTheses('tesis'), empty: { items: [] }, expected: emptyPage },
  { name: 'comentarios', load: () => getCommunityThesisComments(3), empty: { items: [] }, expected: emptyPage },
  { name: 'Biblioteca', load: () => getLibraryTheses(), empty: { items: [], total: 0 }, expected: { items: [], total: 0 } },
])('$name: solo una respuesta válida vacía equivale a vacío', async ({ load, empty, expected }) => {
  request.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({}).mockResolvedValueOnce(empty);
  await expect(load()).resolves.toBeNull();
  await expect(load()).resolves.toBeNull();
  await expect(load()).resolves.toEqual(expected);
});

it('feed y comentarios piden su página y declaran si hay más', async () => {
  request
    .mockResolvedValueOnce({
      items: [{ id: 51 }], total: 60, offset: 50, has_more: true, next_offset: 51,
    })
    .mockResolvedValueOnce({
      items: [{ id: 101 }], total: 101, offset: 100, has_more: false, next_offset: null,
    });
  await expect(getCommunityTheses('SAN', 50)).resolves.toEqual({
    items: [{ id: 51 }], total: 60, offset: 50, hasMore: true, nextOffset: 51,
  });
  expect(request).toHaveBeenLastCalledWith(
    '/api/community-theses?q=SAN&offset=50', { timeoutMs: 8_000, retryOnTimeout: false },
  );
  await expect(getCommunityThesisComments(8, 100)).resolves.toEqual({
    items: [{ id: 101 }], total: 101, offset: 100, hasMore: false, nextOffset: null,
  });
  expect(request).toHaveBeenLastCalledWith(
    '/api/community-theses/8/comments?offset=100', { timeoutMs: 8_000, retryOnTimeout: false },
  );
});

it('Biblioteca distingue el total de la página actual de un total desconocido', async () => {
  const items = [{ id: 7 }];
  request.mockResolvedValueOnce({ items, total: 51 })
    .mockResolvedValueOnce(items)
    .mockResolvedValueOnce({ items, total: 0 })
    .mockResolvedValueOnce({ items });
  await expect(getLibraryTheses()).resolves.toEqual({ items, total: 51 });
  await expect(getLibraryTheses()).resolves.toEqual({ items, total: null });
  await expect(getLibraryTheses()).resolves.toEqual({ items, total: null });
  await expect(getLibraryTheses()).resolves.toEqual({ items, total: null });
  expect(request).toHaveBeenLastCalledWith(
    '/api/knowledge/community/theses?limit=50', { fast: true, retryOnTimeout: false },
  );
});
