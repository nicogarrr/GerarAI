import { beforeEach, describe, expect, it, vi } from 'vitest';

const request = vi.fn();
const auth = vi.fn();
vi.mock('@/lib/research/client', () => ({
  researchRequest: (...a: unknown[]) => request(...a),
  jsonBody: (v: unknown) => JSON.stringify(v),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: () => auth() }));
vi.mock('next/headers', () => ({
  headers: vi.fn(async () => new Headers()),
  cookies: vi.fn(async () => ({ get: () => undefined })),
}));

import { AppError } from '@/lib/types/errors';
import {
  addThesisToCollection,
  createThesisCollection,
  createThesisProposal,
  decideThesisProposal,
  forkThesis,
  getThesisSocialOverview,
  getThesisSocialState,
  markThesisNotificationsRead,
  removeThesisFromCollection,
  subscribeThesisUpdates,
  toggleThesisCommentLike,
  unsubscribeThesisUpdates,
} from '@/lib/actions/thesis-social.actions';

beforeEach(() => {
  request.mockReset();
  auth.mockReset();
  auth.mockResolvedValue({ id: 'u1', username: 'inversor_1' });
});

describe('thesis-social actions', () => {
  it('lecturas devuelven datos y null cuando el backend falla', async () => {
    request.mockResolvedValueOnce({ version: 2 });
    expect(await getThesisSocialState('pltr')).toEqual({ version: 2 });
    expect(request).toHaveBeenCalledWith('/api/thesis/PLTR/social', { timeoutMs: 8000, retryOnTimeout: false });
    request.mockRejectedValueOnce(new Error('offline'));
    expect(await getThesisSocialOverview()).toBeNull();
    expect(auth).not.toHaveBeenCalled();
  });

  it('colecciones: crear, guardar y quitar con ruta y cuerpo', async () => {
    request.mockResolvedValue({ id: 5 });
    expect(await createThesisCollection('Calidad', '', 'public')).toEqual({ ok: true, data: { id: 5 } });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/social/collections', {
      method: 'POST',
      body: '{"name":"Calidad","description":"","visibility":"public"}',
    });
    await addThesisToCollection('pltr', 5);
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/social/collection-item', {
      method: 'POST',
      body: '{"collection_id":5}',
    });
    await removeThesisFromCollection('PLTR', 5);
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/social/collection-item/5', { method: 'DELETE' });
    expect(auth).toHaveBeenCalledTimes(3);
  });

  it('seguir actualizaciones, fork, propuesta, decision y like', async () => {
    request.mockResolvedValue({ ok: true });
    await subscribeThesisUpdates('pltr');
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/social/subscription', { method: 'PUT' });
    await unsubscribeThesisUpdates('PLTR');
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/social/subscription', { method: 'DELETE' });
    await forkThesis('PLTR');
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/social/fork', { method: 'POST' });
    await createThesisProposal('PLTR', 'Titulo', 'Cuerpo');
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/social/proposals', {
      method: 'POST',
      body: '{"title":"Titulo","body":"Cuerpo"}',
    });
    await decideThesisProposal(9, 'accept', 'Entra');
    expect(request).toHaveBeenLastCalledWith('/api/thesis/proposals/9/decision', {
      method: 'POST',
      body: '{"action":"accept","note":"Entra"}',
    });
    await toggleThesisCommentLike(7);
    expect(request).toHaveBeenLastCalledWith('/api/thesis/comments/7/like', { method: 'POST' });
    await markThesisNotificationsRead();
    expect(request).toHaveBeenLastCalledWith('/api/thesis/social/notifications/read', { method: 'POST' });
  });

  it('error del backend llega con estado y mensaje', async () => {
    request.mockRejectedValue(new AppError('Ya tienes una propuesta pendiente en esta version.', 'RESEARCH_API_ERROR', 409));
    expect(await createThesisProposal('PLTR', 'T', 'B')).toEqual({
      ok: false,
      status: 409,
      message: 'Ya tienes una propuesta pendiente en esta version.',
    });
  });
});
