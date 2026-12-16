import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  castThesisVote, createThesisComment, deleteThesisComment, editThesisComment,
  followCommentAuthor, getThesisComments, getThesisVotes, moderateThesisComment,
  removeThesisVote, reportThesisComment, unfollowCommentAuthor,
} from '@/lib/actions/thesis-community.actions';
import {
  addThesisToCollection, createThesisCollection, createThesisProposal, decideThesisProposal,
  deleteThesisCollection, forkThesis, getThesisSocialState, removeThesisFromCollection,
  subscribeThesisUpdates, toggleThesisCommentLike, unsubscribeThesisUpdates,
} from '@/lib/actions/thesis-social.actions';
import {
  createThesisShareLink, getThesisShareState, revokeThesisShareLinks,
} from '@/lib/actions/thesis-share.actions';

const { request, auth, refresh } = vi.hoisted(() => ({
  request: vi.fn(), auth: vi.fn(), refresh: vi.fn(),
}));

vi.mock('@/lib/research/client', () => ({ researchRequest: request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: auth }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => (key: string) => key }));
vi.mock('@/lib/research/backend-error-locale', () => ({ requestLocale: async () => 'es', backendMessageForRequest: async (s: string) => s }));
vi.mock('next/cache', () => ({ revalidatePath: refresh }));

beforeEach(() => {
  vi.clearAllMocks();
  auth.mockResolvedValue({ username: 'inversor' });
  request.mockResolvedValue({ path: '/t/gts_sintetico', active: true, revoked: 1 });
});

describe('CT-19: frontera de tesis sociales', () => {
  it.each([0, -4, 1.5, 2_147_483_648, NaN, Infinity, '7', true, null, {}, ['8']].map(raw => ({ raw })))(
    'rechaza identificadores no válidos (%j) antes del motor, también en el cuerpo', async ({ raw }) => {
      const id = raw as number;
      const writes = await Promise.all([
        addThesisToCollection('AAPL', id), removeThesisFromCollection('AAPL', id),
        deleteThesisCollection(id), decideThesisProposal(id, 'accept', ''),
        toggleThesisCommentLike(id), moderateThesisComment(id, 'restore'),
        reportThesisComment(id, 'abuso'), followCommentAuthor(id), unfollowCommentAuthor(id),
      ]);
      for (const result of writes) expect(result).toMatchObject({ ok: false, status: 422 });
      expect(auth).toHaveBeenCalledTimes(writes.length);
      expect(request).not.toHaveBeenCalled();
    },
  );

  it.each(['', '  ', 'A/B', '..', '%41APL', 'A#B', 'TOOLONG', null, ['AAPL'], {}].map(raw => ({ raw })))(
    'un símbolo no válido (%j) no dispara lecturas, escrituras o revalidaciones', async ({ raw }) => {
      const ticker = raw as string;
      const reads = await Promise.all([
        getThesisComments(ticker), getThesisVotes(ticker), getThesisSocialState(ticker),
        getThesisShareState(ticker),
      ]);
      expect(reads).toEqual([null, null, null, null]);
      const writes = await Promise.all([
        forkThesis(ticker), subscribeThesisUpdates(ticker), unsubscribeThesisUpdates(ticker),
        addThesisToCollection(ticker, 1), removeThesisFromCollection(ticker, 1),
        createThesisProposal(ticker, 'Cambio', 'Explicación'), castThesisVote(ticker),
        removeThesisVote(ticker), createThesisComment(ticker, 'Hola'),
        editThesisComment(ticker, 'Edición'), deleteThesisComment(ticker),
      ]);
      for (const result of writes) expect(result).toMatchObject({ ok: false, status: 422 });
      for (const share of [createThesisShareLink, revokeThesisShareLinks]) {
        const result = await share(ticker);
        expect(result.ok).toBe(false);
        expect(result).not.toHaveProperty('uncertain');
      }
      expect(request).not.toHaveBeenCalled();
      expect(refresh).not.toHaveBeenCalled();
    },
  );

  it('rechaza decisiones, motivos y visibilidades desconocidos', async () => {
    const invalid = 'extra' as never;
    const writes = await Promise.all([
      moderateThesisComment(1, invalid), reportThesisComment(1, invalid),
      decideThesisProposal(1, invalid, ''), createThesisCollection('Nombre', '', invalid),
    ]);
    for (const result of writes) expect(result).toMatchObject({ ok: false, status: 422 });
    expect(request).not.toHaveBeenCalled();
  });

  it('aplica los límites de los servicios antes de enviar textos a la API', async () => {
    const writes = await Promise.all([
      createThesisComment('AAPL', '   '), editThesisComment('AAPL', 'a'.repeat(281)),
      createThesisCollection('a'.repeat(81), '', 'private'),
      createThesisCollection('Nombre', 'a'.repeat(281), 'public'),
      createThesisProposal('AAPL', 'a'.repeat(121), 'Cuerpo'),
      createThesisProposal('AAPL', 'Título', 'a'.repeat(2001)),
      createThesisProposal('AAPL', 'Título', {} as string),
      decideThesisProposal(1, 'reject', 'a'.repeat(501)),
    ]);
    for (const result of writes) expect(result).toMatchObject({ ok: false, status: 422 });
    expect(request).not.toHaveBeenCalled();
  });

  it('conserva los símbolos de bolsa y codifica una vez; solo revalida el símbolo normalizado', async () => {
    for (const ticker of ['BRK.B', 'SAN.MC', 'NOVO-B.CO', '^GSPC', 'EURUSD=X', '0700.HK']) {
      const input = ' ' + ticker.toLowerCase() + ' ';
      expect((await subscribeThesisUpdates(input)).ok).toBe(true);
      expect(request).toHaveBeenLastCalledWith('/api/thesis/' + encodeURIComponent(ticker) + '/social/subscription', { method: 'PUT' });
      expect((await createThesisShareLink(input)).ok).toBe(true);
      expect(request).toHaveBeenLastCalledWith('/api/thesis/' + encodeURIComponent(ticker) + '/share', { method: 'POST' });
      expect(refresh).toHaveBeenCalledWith('/research/' + ticker);
    }
  });

  it('acepta los límites inclusivos, cuenta puntos de código y conserva textos opcionales vacíos', async () => {
    expect((await addThesisToCollection('AAPL', 2_147_483_647)).ok).toBe(true);
    expect(request).toHaveBeenLastCalledWith('/api/thesis/AAPL/social/collection-item', {
      method: 'POST', body: JSON.stringify({ collection_id: 2_147_483_647 }),
    });
    expect((await toggleThesisCommentLike(1)).ok).toBe(true);
    expect(request).toHaveBeenLastCalledWith('/api/thesis/comments/1/like', { method: 'POST' });
    expect((await createThesisCollection('a'.repeat(80), '', 'private')).ok).toBe(true);
    expect((await createThesisComment('AAPL', '📌'.repeat(280))).ok).toBe(true);
    expect((await createThesisProposal('AAPL', 'a'.repeat(120), 'b'.repeat(2000))).ok).toBe(true);
    expect((await decideThesisProposal(1, 'accept', '')).ok).toBe(true);
  });

  it('no sustituye la autenticación ni la elección de alias por errores de entrada', async () => {
    auth.mockRejectedValueOnce(new Error('redirect'));
    await expect(deleteThesisCollection(-1)).rejects.toThrow('redirect');
    auth.mockResolvedValueOnce({ username: null });
    expect(await createThesisComment('AAPL', '')).toMatchObject({ ok: false, status: null, code: expect.any(String) });
    expect(request).not.toHaveBeenCalled();
  });
});
