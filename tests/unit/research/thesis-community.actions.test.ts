import { beforeEach, describe, expect, it, vi } from 'vitest';

const request = vi.fn();
const auth = vi.fn();
vi.mock('@/lib/research/client', () => ({
  researchRequest: (...a: unknown[]) => request(...a),
  jsonBody: (v: unknown) => JSON.stringify(v),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: () => auth() }));
// getT lee la cookie de locale: sin request scope en el test, cookie ausente = es.
vi.mock('next/headers', () => ({
  headers: vi.fn(async () => new Headers()),
  cookies: vi.fn(async () => ({ get: () => undefined })),
}));

import { AppError } from '@/lib/types/errors';
import {
  castThesisVote,
  createThesisComment,
  deleteThesisComment,
  editThesisComment,
  followCommentAuthor,
  getCommentReviewQueue,
  getThesisComments,
  getThesisVotes,
  moderateThesisComment,
  removeThesisVote,
  reportThesisComment,
  unfollowCommentAuthor,
} from '@/lib/actions/thesis-community.actions';

const summary = { thesis_version_id: 1, version: 1, vote_count: 2, holder_vote_count: 1, my_vote: true, few_votes: true, label: 'x' };

beforeEach(() => {
  request.mockReset();
  auth.mockReset();
  // Por defecto la sesión tiene nombre público; los casos que prueban su
  // ausencia lo anulan explícitamente.
  auth.mockResolvedValue({ id: 'u1', username: 'inversor_1' });
});

describe('thesis-community actions', () => {
  it('lecturas devuelven datos y null cuando el backend falla', async () => {
    request.mockResolvedValueOnce(summary);
    expect(await getThesisVotes('pltr')).toEqual(summary);
    expect(request).toHaveBeenCalledWith('/api/thesis/PLTR/votes', { timeoutMs: 8000 });
    request.mockRejectedValueOnce(new Error('offline'));
    expect(await getThesisComments('PLTR')).toBeNull();
    request.mockRejectedValueOnce(new Error('offline'));
    expect(await getThesisVotes('PLTR')).toBeNull();
    expect(auth).not.toHaveBeenCalled();
  });

  it('votar y quitar voto: autenticado, método y ruta', async () => {
    request.mockResolvedValue(summary);
    expect(await castThesisVote('pltr')).toEqual({ ok: true, data: summary });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/vote', { method: 'PUT' });
    expect(await removeThesisVote('PLTR')).toEqual({ ok: true, data: summary });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/vote', { method: 'DELETE' });
    expect(auth).toHaveBeenCalledTimes(2);
  });

  it('comentar, editar y borrar: cuerpo y método correctos', async () => {
    const item = { id: 3 };
    request.mockResolvedValue(item);
    expect(await createThesisComment('PLTR', 'hola')).toEqual({ ok: true, data: item });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/comment', { method: 'POST', body: '{"body":"hola"}' });
    expect(await editThesisComment('PLTR', 'editado')).toEqual({ ok: true, data: item });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/comment', { method: 'PATCH', body: '{"body":"editado"}' });
    request.mockResolvedValue({ deleted: true });
    expect(await deleteThesisComment('PLTR')).toEqual({ ok: true, data: { deleted: true } });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/comment', { method: 'DELETE' });
    expect(auth).toHaveBeenCalledTimes(3);
  });

  it('comentar sin username: pide elegir nombre y no llama al backend', async () => {
    auth.mockResolvedValue({ id: 'u1', username: null });
    const result = await createThesisComment('PLTR', 'hola');
    expect(result).toEqual({
      ok: false,
      status: null,
      code: 'USERNAME_REQUIRED',
      message: 'Elige un nombre de usuario para comentar.',
    });
    expect(request).not.toHaveBeenCalled();
  });

  it('votar no exige username: la cuenta antigua vota igual', async () => {
    auth.mockResolvedValue({ id: 'u1', username: null });
    request.mockResolvedValue(summary);
    expect(await castThesisVote('pltr')).toEqual({ ok: true, data: summary });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/PLTR/vote', { method: 'PUT' });
  });

  it('reportar usa la ruta plana con el id y el motivo', async () => {
    request.mockResolvedValue({ reported: true });
    expect(await reportThesisComment(7, 'spam')).toEqual({ ok: true, data: { reported: true } });
    expect(request).toHaveBeenCalledWith('/api/thesis/comments/7/report', { method: 'POST', body: '{"reason":"spam"}' });
    expect(auth).toHaveBeenCalledTimes(1);
  });

  it('seguir y dejar de seguir: ruta plana con el id del comentario, POST y DELETE, autenticado', async () => {
    request.mockResolvedValueOnce({ followed: true, author: 'ana' });
    expect(await followCommentAuthor(7)).toEqual({ ok: true, data: { followed: true, author: 'ana' } });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/comments/7/follow', { method: 'POST' });
    request.mockResolvedValueOnce({ followed: false });
    expect(await unfollowCommentAuthor(7)).toEqual({ ok: true, data: { followed: false } });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/comments/7/follow', { method: 'DELETE' });
    expect(auth).toHaveBeenCalledTimes(2);
  });

  it.each([
    [404, 'Comentario no encontrado.'],
    [422, 'No puedes seguirte a ti mismo.'],
    [429, 'Maximo 50 inversores seguidos.'],
  ])('seguir: el %i del backend llega con su estado y su mensaje en español', async (status, message) => {
    request.mockRejectedValue(new AppError(message, 'RESEARCH_API_ERROR', status));
    expect(await followCommentAuthor(7)).toEqual({ ok: false, status, message });
  });

  it.each([
    [404, 'Company not found'],
    [409, 'Thesis is not publishable'],
    [403, 'Tenant context required'],
  ])('seguir: el %i en inglés del motor sale en español', async (status, detail) => {
    request.mockRejectedValue(new AppError(detail, 'RESEARCH_API_ERROR', status));
    const result = await followCommentAuthor(7);
    expect(result).toMatchObject({ ok: false, status });
    const message = result.ok === false ? result.message : '';
    expect(message).not.toBe(detail);
    expect(message).not.toMatch(/\b(not|found|publishable|tenant|context|required|thesis|company)\b/i);
    expect(message.length).toBeGreaterThan(10);
  });

  it('seguir: un 5xx no filtra detalle interno', async () => {
    request.mockRejectedValue(new AppError('Research engine unavailable for /api/thesis/comments/7/follow', 'EXTERNAL_API_ERROR', 502));
    expect(await followCommentAuthor(7)).toEqual({ ok: false, status: 502, message: 'No se pudo completar la operación. Inténtalo de nuevo.' });
  });

  it('cola de moderación: lectura, forma inesperada y acciones', async () => {
    const hidden = [{ id: 4, body: 'x', company_id: 1, hidden_reason: 'reports', reports: { spam: 3 } }];
    request.mockResolvedValueOnce({ hidden });
    expect(await getCommentReviewQueue()).toEqual({ ok: true, data: hidden });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/comments/review', { timeoutMs: 8000 });
    request.mockResolvedValueOnce({ unexpected: true });
    expect(await getCommentReviewQueue()).toEqual({ ok: true, data: [] });
    request.mockResolvedValueOnce({ id: 4, status: 'visible' });
    expect(await moderateThesisComment(4, 'restore')).toEqual({ ok: true, data: { id: 4, status: 'visible' } });
    expect(request).toHaveBeenLastCalledWith('/api/thesis/comments/4/moderate', { method: 'POST', body: '{"action":"restore"}' });
    expect(auth).toHaveBeenCalledTimes(3);
  });

  it('un AppError del backend llega con su estado y mensaje', async () => {
    request.mockRejectedValue(new AppError('Solo comentan quienes tienen posicion en esta empresa.', 'RESEARCH_API_ERROR', 403));
    const result = await createThesisComment('PLTR', 'hola');
    expect(result).toEqual({ ok: false, status: 403, message: 'Solo comentan quienes tienen posicion en esta empresa.' });
  });

  it('un 502 del motor no enseña ruta interna ni inglés: mensaje genérico', async () => {
    request.mockRejectedValue(
      new AppError('Research engine unavailable for /api/thesis/AAPL/vote (timeout de 8000 ms); reintenta en unos segundos.', 'EXTERNAL_API_ERROR', 502),
    );
    const result = await castThesisVote('AAPL');
    expect(result).toEqual({ ok: false, status: 502, message: 'No se pudo completar la operación. Inténtalo de nuevo.' });
  });

  it('un 5xx sin detail (500 Internal Server Error) también va al genérico', async () => {
    request.mockRejectedValue(new AppError('500 Internal Server Error', 'RESEARCH_API_ERROR', 500));
    const result = await reportThesisComment(1, 'spam');
    expect(result).toEqual({ ok: false, status: 500, message: 'No se pudo completar la operación. Inténtalo de nuevo.' });
  });

  it('un AppError sin mensaje cae en el genérico', async () => {
    request.mockRejectedValue(new AppError('', 'RESEARCH_API_ERROR', 500));
    const result = await removeThesisVote('PLTR');
    expect(result).toEqual({ ok: false, status: 500, message: 'No se pudo completar la operación. Inténtalo de nuevo.' });
  });

  it('un error desconocido devuelve mensaje genérico sin filtrar detalles', async () => {
    request.mockRejectedValue(new Error('socket hang up'));
    const result = await castThesisVote('PLTR');
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.status).toBeNull();
      expect(result.message).not.toContain('socket');
    }
  });
});
