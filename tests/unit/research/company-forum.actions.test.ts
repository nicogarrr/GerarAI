import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppError } from '@/lib/types/errors';
import {
  deleteCompanyPost, getCompanyForum, getForumReview, moderateCompanyPost,
  publishCompanyPost, reportCompanyPost,
} from '@/lib/actions/company-forum.actions';

const { request, auth } = vi.hoisted(() => ({ request: vi.fn(), auth: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: auth }));
vi.mock('next/headers', () => ({
  headers: vi.fn(async () => new Headers()), cookies: vi.fn(async () => ({ get: () => undefined })),
}));

const empty = { ticker: 'NVDA', posts: [], parent: null, next_before: null };
beforeEach(() => {
  request.mockReset();
  auth.mockReset().mockResolvedValue({ username: 'norte' });
});

describe('foro por empresa · acciones', () => {
  it('pide sesión también para leer; no presenta un error como una conversación vacía', async () => {
    auth.mockRejectedValueOnce(new AppError('auth', 'AUTH', 401));
    expect(await getCompanyForum('NVDA')).toMatchObject({ ok: false, status: 401 });
    expect(request).not.toHaveBeenCalled();
    for (const bad of [null, {}, { ...empty, ticker: 'MSFT' }, { ...empty, posts: [{ hidden: true, mine: false }] }]) {
      request.mockResolvedValueOnce(bad);
      expect(await getCompanyForum('NVDA')).toMatchObject({ ok: false });
    }
    request.mockResolvedValueOnce(empty);
    expect(await getCompanyForum('nvda')).toEqual({ ok: true, data: empty });
  });

  it('solo acepta la ruta de un ticker y la respuesta del hilo solicitado', async () => {
    expect(await getCompanyForum('NVDA/otro')).toMatchObject({ ok: false });
    expect(await getCompanyForum('NVDA', 1.5)).toMatchObject({ ok: false });
    expect(await getCompanyForum('NVDA', null, 0)).toMatchObject({ ok: false });
    expect(request).not.toHaveBeenCalled();
    request.mockResolvedValueOnce(empty);
    expect(await getCompanyForum('NVDA', 10, 4)).toMatchObject({ ok: false });
    expect(request).toHaveBeenCalledWith('/api/discussion/NVDA/posts?before=10&reply_to=4', expect.anything());
    const page = { ...empty, ticker: 'BRK.B', parent: { id: 4 } };
    request.mockResolvedValueOnce(page);
    expect(await getCompanyForum('BRK-B', null, 4)).toMatchObject({ ok: true, data: page });
  });

  it('no publica con otro username ni manda datos de perfil, ni reintenta escrituras', async () => {
    auth.mockResolvedValueOnce({ username: null });
    expect(await publishCompanyPost('NVDA', 'Texto', null, 'norte')).toMatchObject({ ok: false, status: 403 });
    expect(await publishCompanyPost('NVDA', 'Texto', null, 'sur')).toMatchObject({ ok: false, status: 403 });
    expect(await publishCompanyPost('NVDA', ' ', null, 'norte')).toMatchObject({ ok: false, status: 422 });
    expect(request).not.toHaveBeenCalled();
    request.mockResolvedValueOnce({ id: 2 });
    await publishCompanyPost('nvda', 'Texto', 1, 'norte');
    expect(request).toHaveBeenCalledWith('/api/discussion/NVDA/posts',
      { method: 'POST', body: JSON.stringify({ body: 'Texto', reply_to: 1, attach_thesis: false, evidence_url: null }), retryOnRateLimit: false });
  });

  it('separa borrar, reportar y moderar del circuito de las tesis; no expone errores internos', async () => {
    await reportCompanyPost('NVDA', 4, 'spam');
    expect(request).toHaveBeenLastCalledWith('/api/discussion/NVDA/posts/4/report',
      { method: 'POST', body: JSON.stringify({ reason: 'spam' }) });
    await deleteCompanyPost('NVDA', 4);
    expect(request).toHaveBeenLastCalledWith('/api/discussion/NVDA/posts/4', { method: 'DELETE' });
    request.mockRejectedValueOnce(new AppError('interno', 'AUTH', 403));
    const review = await getForumReview();
    expect(review).toMatchObject({ ok: false, status: 403 });
    expect(JSON.stringify(review)).not.toContain('interno');
    await moderateCompanyPost(4, 'restore');
    expect(request).toHaveBeenLastCalledWith('/api/discussion/posts/4/moderate',
      { method: 'POST', body: JSON.stringify({ action: 'restore' }) });
  });
});
