'use server';

import type { CommunityWrite, ThesisReportReason } from '@/lib/actions/thesis-community.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { validateUsername } from '@/lib/auth/username-policy';
import { getT } from '@/lib/i18n/server';
import { jsonBody, researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';
import { canonicalRedirectTicker } from '@/lib/research/canonical-ticker';
import { looksLikeTicker } from '@/lib/research/ticker-shape';
import { AppError } from '@/lib/types/errors';

export type ForumFeed = components['schemas']['ForumFeed'];
export type ForumHubPost = components['schemas']['ForumHubPost'];
// followed_recent llega con este PR; un motor anterior no lo trae y el hub
// lo muestra vacío en vez de declarar todo el agregado no disponible.
export type ForumHub = components['schemas']['ForumHub'] & {
  followed_recent?: ForumHubPost[];
};
// followed llega con el seguimiento de autores del foro; un motor
// anterior no lo trae y el botón nace en «Seguir» sin romper el feed.
export type ForumPost = components['schemas']['ForumPost'] & { followed?: boolean };
export type ForumPreview = components['schemas']['ForumPreview'];
type Review = components['schemas']['ForumReview'];
type Vote = components['schemas']['ForumVoteResult'];
type Report = components['schemas']['ForumReportResult'];

const validId = (id: number) => Number.isSafeInteger(id) && id > 0 && id <= 2_147_483_647;
const url = (ticker: string) => {
  if (typeof ticker !== 'string' || ticker.includes('%') || !looksLikeTicker(ticker)) {
    throw new AppError('ticker', 'INPUT', 404);
  }
  return `/api/discussion/${encodeURIComponent(ticker.trim().toUpperCase())}/posts`;
};

async function run<T>(task: (username: string | null) => Promise<T>): Promise<CommunityWrite<T>> {
  try {
    const { username } = await requireAuthenticatedUser();
    return { ok: true, data: await task(username) };
  } catch (error) {
    const t = await getT();
    const status = error instanceof AppError ? error.statusCode : null;
    const message = status === 401 ? t('ui.thesisCommunity.signIn')
      : status === 403 ? t('research.forum.denied')
      : status === 404 ? t('research.forum.unavailable')
      : status === 409 ? t('research.forum.duplicate')
      : status === 423 ? t('research.forum.suspended')
      : status === 422 ? t('research.forum.invalid')
      : status === 429 ? t('research.forum.limit')
      : t('research.forum.failure');
    return { ok: false, status, message };
  }
}

export async function getCompanyForum(ticker: string, before: number | null = null, replyTo: number | null = null) {
  return run<ForumFeed>(async () => {
    const query = new URLSearchParams();
    if (before !== null && !validId(before)) throw new AppError('before', 'INPUT', 404);
    if (replyTo !== null && !validId(replyTo)) throw new AppError('reply', 'INPUT', 404);
    if (before !== null) query.set('before', String(before));
    if (replyTo !== null) query.set('reply_to', String(replyTo));
    const data = await researchRequest<ForumFeed>(url(ticker) + (query.size ? `?${query}` : ''), {
      fast: true, retryOnTimeout: false,
    });
    // Un motor antiguo o una respuesta sin contrato no son un foro vacío.
    const expected = ticker.trim().toUpperCase();
    if (!Array.isArray(data?.posts) || !data.ticker ||
        (data.ticker !== expected && canonicalRedirectTicker(expected, data.ticker) !== data.ticker) ||
        (data.parent?.id ?? null) !== replyTo ||
        data.posts.some(post => (post.hidden && !post.mine) || (replyTo !== null && post.reply_to?.id !== replyTo))) {
      throw new Error('forum');
    }
    return data;
  });
}

/**
 * Los enlaces del hub identifican un comentario, no una página. Si ya
 * salió de los últimos, el cursor exclusivo por id permite recuperarlo
 * en una lectura acotada. Nunca sustituirlo por el vecino ni traer al
 * cliente el resto de esa página antigua.
 */
export async function getCompanyForumAtPost(ticker: string, id: number): Promise<CommunityWrite<ForumFeed>> {
  const latest = await getCompanyForum(ticker);
  if (!latest.ok || !validId(id) || !latest.data.next_before || id >= latest.data.next_before ||
      latest.data.posts.some(post => post.id === id)) return latest;
  const older = await getCompanyForum(latest.data.ticker, id + 1);
  if (!older.ok) return older;
  const selected = older.data.posts.find(post => post.id === id && !post.hidden);
  if (!selected) return latest;
  return { ok: true, data: { ...latest.data, posts: [...latest.data.posts, selected] } };
}

export async function publishCompanyPost(ticker: string, body: string, replyTo: number | null, expectedUsername: string, options: { attachThesis?: boolean; evidenceUrl?: string } = {}) {
  return run<ForumPost>(async (username) => {
    // Si la sesión cambió desde la vista previa, no publicar como otra persona.
    // El username NUNCA se manda en el cuerpo: lo obtiene el motor de la sesión.
    if (!username || !validateUsername(username).ok || username !== expectedUsername) {
      throw new AppError('username', 'INPUT', 403);
    }
    if (replyTo !== null && !validId(replyTo)) throw new AppError('reply', 'INPUT', 404);
    if (typeof body !== 'string' || !body.trim() || body.length > 280) throw new AppError('body', 'INPUT', 422);
    const evidenceUrl = options.evidenceUrl?.trim() || null;
    if (evidenceUrl && (evidenceUrl.length > 500 || !evidenceUrl.startsWith('https://'))) {
      throw new AppError('evidence', 'INPUT', 422);
    }
    return researchRequest<ForumPost>(url(ticker), {
      method: 'POST',
      body: jsonBody({
        body, reply_to: replyTo,
        attach_thesis: options.attachThesis === true,
        evidence_url: evidenceUrl,
      }),
      retryOnRateLimit: false,
    });
  });
}

export async function deleteCompanyPost(ticker: string, id: number) {
  return run<{ deleted: boolean }>(async () => {
    if (!validId(id)) throw new AppError('post', 'INPUT', 404);
    return researchRequest(`${url(ticker)}/${id}`, { method: 'DELETE' });
  });
}

export async function reportCompanyPost(ticker: string, id: number, reason: ThesisReportReason) {
  return run<Report>(async () => {
    if (!validId(id)) throw new AppError('post', 'INPUT', 404);
    return researchRequest(`${url(ticker)}/${id}/report`, { method: 'POST', body: jsonBody({ reason }) });
  });
}

export async function getForumReview() {
  return run<Review>(async () => {
    const data = await researchRequest<Review>('/api/discussion/review', { fast: true, retryOnTimeout: false });
    if (!Array.isArray(data?.items)) throw new Error('forum review');
    return data;
  });
}

export async function toggleHelpfulCompanyPost(ticker: string, id: number) {
  return run<Vote>(async () => {
    if (!validId(id)) throw new AppError('post', 'INPUT', 404);
    return researchRequest<Vote>(`${url(ticker)}/${id}/helpful`, { method: 'POST' });
  });
}

/** Seguir/dejar de seguir al autor de un comentario del foro. Anclado al
 * comentario: el alias puede reasignarse y no identifica el perfil. */
export async function followForumAuthor(ticker: string, id: number) {
  return run<{ followed: boolean; author?: string }>(async () => {
    if (!validId(id)) throw new AppError('post', 'INPUT', 404);
    return researchRequest(`${url(ticker)}/${id}/follow`, { method: 'POST', retryOnRateLimit: false });
  });
}

export async function unfollowForumAuthor(ticker: string, id: number) {
  return run<{ followed: boolean }>(async () => {
    if (!validId(id)) throw new AppError('post', 'INPUT', 404);
    return researchRequest(`${url(ticker)}/${id}/follow`, { method: 'DELETE' });
  });
}

export async function moderateCompanyPost(id: number, action: 'restore' | 'remove' | 'suspend') {
  return run<{ id: number; status: string }>(async () => {
    if (!validId(id)) throw new AppError('post', 'INPUT', 404);
    return researchRequest(`/api/discussion/posts/${id}/moderate`, { method: 'POST', body: jsonBody({ action }) });
  });
}


export type ForumHubActive = components['schemas']['ForumHubActive'];
export type ForumHubFollowed = components['schemas']['ForumHubFollowed'];

/**
 * Agregado del hub de Comunidad en una sola llamada: actividad de tus
 * seguidas, foros activos (30 días) y comentarios recientes. Los
 * tickers solo acotan el resumen; el motor valida su forma y el tope.
 */
export async function getCommunityHub(tickers: string[]) {
  return run<ForumHub>(async () => {
    const clean = [...new Set(tickers.map((ticker) => ticker.trim().toUpperCase()))]
      .filter((ticker) => looksLikeTicker(ticker))
      .slice(0, 50);
    const query = clean.length ? `?tickers=${encodeURIComponent(clean.join(','))}` : '';
    const data = await researchRequest<ForumHub>(`/api/discussion/hub${query}`, {
      fast: true, retryOnTimeout: false,
    });
    // Un motor antiguo o una respuesta sin contrato no son un hub vacío.
    if (!Array.isArray(data?.recent) || !Array.isArray(data?.active) || !Array.isArray(data?.followed) ||
        !Array.isArray(data?.leaders) || !data.me ||
        (data.followed_recent !== undefined && !Array.isArray(data.followed_recent)) ||
        data.recent.some((post) => !post.ticker || typeof post.body !== 'string')) {
      throw new Error('forum hub');
    }
    return { ...data, followed_recent: data.followed_recent ?? [] };
  });
}
