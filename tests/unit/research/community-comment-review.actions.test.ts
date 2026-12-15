import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  decideUploadedComment, getUploadedCommentReview, reportUploadedComment,
} from '@/lib/actions/community-comment-review.actions';
import { REPORT_REASONS } from '@/lib/research/community-comment-review';
import { AppError } from '@/lib/types/errors';

const { request, auth, refresh } = vi.hoisted(() => ({
  request: vi.fn(), auth: vi.fn(), refresh: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest: request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: auth }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => (key: string) => key }));
vi.mock('next/cache', () => ({ revalidatePath: refresh }));

const row = { id: 8, publication_id: 17, body: 'Texto', status: 'visible', reports: { spam: 1 }, created_at: '2026-03-04T12:00:00Z' };
const base = '/api/community-theses';

beforeEach(() => {
  vi.resetAllMocks();
  auth.mockResolvedValue({ username: 'lector' });
});

describe('CT-12: acciones de comentarios en tesis subidas', () => {
  it.each(REPORT_REASONS)('reporta el comentario de su publicación por %s, sin reintentos', async reason => {
    request.mockResolvedValueOnce({ reported: true });
    expect(await reportUploadedComment(17, 8, reason)).toEqual({ ok: true, data: { reported: true } });
    expect(auth).toHaveBeenCalledOnce();
    expect(request).toHaveBeenCalledExactlyOnceWith(base + '/17/comments/8/report', expect.objectContaining({
      method: 'POST', body: JSON.stringify({ reason }), retryOnTimeout: false, retryOnRateLimit: false,
    }));
    expect(refresh).not.toHaveBeenCalled();
  });

  it('pide solo la cola elegida, sin caché, y avanza con su cursor', async () => {
    request.mockResolvedValueOnce({ items: [{ ...row, internal: 'x' }], next_after_id: 8 });
    expect(await getUploadedCommentReview('pending', 3)).toEqual({ ok: true, data: { items: [row], next_after_id: 8 } });
    expect(request).toHaveBeenLastCalledWith(base + '/moderation/comments?state=pending&after_id=3&limit=25',
      expect.objectContaining({ cache: 'no-store' }));
    request.mockResolvedValueOnce({ items: [{ ...row, status: 'removed' }], next_after_id: null });
    expect((await getUploadedCommentReview('removed')).ok).toBe(true);
    expect(request).toHaveBeenLastCalledWith(base + '/moderation/comments?state=removed&after_id=0&limit=25',
      expect.objectContaining({ cache: 'no-store' }));
  });

  it.each([
    {}, { items: [] }, { items: [], next_after_id: 4 },
    { items: [row, row], next_after_id: null },
    { items: [row], next_after_id: 6 },
    { items: [{ ...row, reports: null }], next_after_id: null },
    { items: [{ ...row, status: 'removed' }], next_after_id: null },
  ])('una respuesta de cola incoherente no es un vacío ni una fila utilizable (%#)', async payload => {
    request.mockResolvedValueOnce(payload);
    expect((await getUploadedCommentReview()).ok).toBe(false);
  });

  it('valida IDs, motivo, estado y decisión antes del motor, pero no antes de exigir sesión', async () => {
    const bad = 'otro_valor' as never;
    const results = await Promise.all([
      reportUploadedComment(-1, 8, 'spam'), reportUploadedComment(17, '8' as never, 'spam'),
      reportUploadedComment(17, 8, bad), decideUploadedComment(8, bad),
      decideUploadedComment(0.5, 'remove'), getUploadedCommentReview(bad),
      getUploadedCommentReview('pending', 2147483648),
    ]);
    for (const result of results) expect(result).toMatchObject({ ok: false, status: 422 });
    expect(auth).toHaveBeenCalledTimes(results.length);
    expect(request).not.toHaveBeenCalled();
    auth.mockRejectedValueOnce(new Error('redirect'));
    await expect(getUploadedCommentReview()).rejects.toThrow('redirect');
    expect(request).not.toHaveBeenCalled();
  });

  it.each([401, 403, 404, 429, 500])('muestra el estado %i sin texto interno y no repite', async status => {
    request.mockRejectedValueOnce(new AppError('internal', 'API', status));
    const result = await reportUploadedComment(17, 8, 'spam');
    expect(result).toMatchObject({ ok: false, status, message: expect.not.stringContaining('internal') });
    expect(request).toHaveBeenCalledOnce();
  });

  it('no confirma una respuesta sin éxito explícito o que pertenece a otra fila', async () => {
    request.mockResolvedValueOnce({ reported: false });
    expect((await reportUploadedComment(17, 8, 'otro')).ok).toBe(false);
    request.mockResolvedValueOnce({ id: 7, status: 'removed' });
    expect((await decideUploadedComment(8, 'remove')).ok).toBe(false);
    request.mockResolvedValueOnce({ id: 8, status: 'removed' });
    expect((await decideUploadedComment(8, 'restore')).ok).toBe(false);
    expect(refresh).not.toHaveBeenCalled();
  });

  it.each(['remove', 'restore'] as const)('sincroniza Comunidad solo después de confirmar %s', async action => {
    const data = { id: 8, status: action === 'remove' ? 'removed' : 'visible' };
    request.mockResolvedValueOnce(data);
    expect(await decideUploadedComment(8, action)).toEqual({ ok: true, data });
    expect(request).toHaveBeenCalledExactlyOnceWith(base + '/moderation/comments/8', expect.objectContaining({
      method: 'POST', body: JSON.stringify({ action }), retryOnTimeout: false, retryOnRateLimit: false,
    }));
    expect(refresh).toHaveBeenCalledExactlyOnceWith('/comunidad');
  });
});
