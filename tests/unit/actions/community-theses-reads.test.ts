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

it.each([
  { name: 'feed', load: () => getCommunityTheses('tesis'), empty: { items: [] } },
  { name: 'comentarios', load: () => getCommunityThesisComments(3), empty: { items: [] } },
  { name: 'Biblioteca', load: () => getLibraryTheses(), empty: [] },
])('$name: solo una respuesta válida vacía equivale a []', async ({ load, empty }) => {
  request.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({}).mockResolvedValueOnce(empty);
  await expect(load()).resolves.toBeNull();
  await expect(load()).resolves.toBeNull();
  await expect(load()).resolves.toEqual([]);
});
