import { beforeEach, expect, it, vi } from 'vitest';

import {
  copyInvestorPortfolio, followInvestor, getMyProfileSettings, updateMyProfileSettings,
} from '@/lib/actions/investor-profile.actions';
import { AppError, AuthenticationError } from '@/lib/types/errors';

const api = vi.hoisted(() => ({ request: vi.fn(), auth: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: api.request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: api.auth }));

beforeEach(() => {
  vi.resetAllMocks();
  api.auth.mockResolvedValue({ id: 'me' });
});

it('sin sesión no contacta con el motor ni devuelve datos internos', async () => {
  api.auth.mockRejectedValueOnce(new AuthenticationError('interno'));
  expect(await followInvestor('ana')).toEqual({ ok: false, status: 401 });
  expect(api.request).not.toHaveBeenCalled();
});

it('la copia conserva el motivo de negocio pero no el detalle de una caída', async () => {
  api.request.mockRejectedValueOnce(new AppError('Sin símbolos para copiar.', 'RESEARCH_API_ERROR', 409))
    .mockRejectedValueOnce(new AppError('detalle interno', 'RESEARCH_API_ERROR', 503));
  expect(await copyInvestorPortfolio('ana')).toEqual({ ok: false, status: 409, message: 'Sin símbolos para copiar.' });
  expect(await copyInvestorPortfolio('ana')).toEqual({ ok: false, status: 503 });
});

it('un contrato de lectura incompleto no equivale a username nulo', async () => {
  api.request.mockResolvedValueOnce({});
  expect(await getMyProfileSettings()).toMatchObject({ ok: false });
});

it('el perfil cerrado no envía un permiso latente de cartera', async () => {
  api.request.mockResolvedValueOnce({ username: 'ana', bio: '', profile_public: false, portfolio_public: false, exists: true });
  await updateMyProfileSettings({ bio: '', profile_public: false, portfolio_public: true });
  expect(JSON.parse(api.request.mock.calls[0][1].body)).toEqual({ bio: '', profile_public: false, portfolio_public: false });
});

it('no interpreta texto como permiso de publicación', async () => {
  const result = await updateMyProfileSettings({
    bio: '', profile_public: 'false' as unknown as boolean, portfolio_public: true,
  });
  expect(result.ok).toBe(false);
  expect(api.request).not.toHaveBeenCalled();
});
