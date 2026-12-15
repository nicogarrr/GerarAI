import { beforeEach, expect, it, vi } from 'vitest';

import { copySharedList } from '@/lib/actions/shared-lists.actions';
import { AppError, AuthenticationError } from '@/lib/types/errors';

const api = vi.hoisted(() => ({ request: vi.fn(), auth: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: api.request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: api.auth }));

beforeEach(() => {
  vi.resetAllMocks();
  api.auth.mockResolvedValue({ id: 'fixture' });
});

it('no copia ni devuelve la excepción de autenticación cuando no hay sesión', async () => {
  api.auth.mockRejectedValueOnce(new AuthenticationError('privado'));
  expect(await copySharedList('gls_fixture')).toEqual({ ok: false, status: 401 });
  expect(api.request).not.toHaveBeenCalled();
});

it('copia solo con un token de lista y no reintenta', async () => {
  expect((await copySharedList('incorrecto')).ok).toBe(false);
  expect(api.request).not.toHaveBeenCalled();
  api.request.mockResolvedValueOnce({ added: 0, already: 1, title: 'Favoritas' });
  expect(await copySharedList('gls_fixture')).toMatchObject({ ok: true, data: { added: 0, already: 1 } });
  expect(api.request).toHaveBeenCalledExactlyOnceWith('/api/community/lists/by-token/gls_fixture/copy', {
    method: 'POST', retryOnRateLimit: false,
  });
});

it('no convierte una respuesta incompleta en éxito ni un error interno en texto para mostrar', async () => {
  api.request.mockResolvedValueOnce({}).mockRejectedValueOnce(new AppError('privado', 'INTERNAL', 500));
  expect((await copySharedList('gls_fixture')).ok).toBe(false);
  expect(await copySharedList('gls_fixture')).not.toHaveProperty('message', 'privado');
});
