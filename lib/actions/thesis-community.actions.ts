'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { USERNAME_REQUIRED_CODE } from '@/lib/auth/username-policy';
import { getT } from '@/lib/i18n/server';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { ThesisInputError, checkedChoice, checkedText, positiveId, thesisPath as path } from '@/lib/research/thesis-social-input';
import { AppError } from '@/lib/types/errors';

/**
 * Comunidad sobre tesis publicadas: voto «me resulta útil» y comentarios
 * cortos de titulares. Las reglas (solo holders comentan, 280 caracteres,
 * seudónimo, reportes que cuentan solo de titulares) las impone el backend;
 * aquí validamos la forma de entrada antes de transportar la llamada.
 *
 * Las lecturas devuelven null cuando el backend no responde o no hay tesis
 * publicada: la página de tesis no cae por la comunidad. Las escrituras
 * devuelven un resultado con el mensaje del backend (ya en español) para
 * enseñarlo tal cual: 401 «inicia sesión», 403 «solo titulares», 409/429.
 */

export type ThesisVotesSummary = {
  thesis_version_id: number;
  version: number;
  vote_count: number;
  holder_vote_count: number;
  my_vote: boolean | null;
  few_votes: boolean;
  label: string;
};

export type ThesisCommentItem = {
  id: number;
  author: string;
  body: string;
  created_at: string;
  edited: boolean;
  mine: boolean;
  // Fase 3: la identidad del autor nunca viaja; solo si la sigues (false en lo propio).
  followed?: boolean;
  can_follow?: boolean;
  like_count?: number;
  like_count_verified?: boolean;
  my_like?: boolean;
  status: 'visible' | 'hidden' | 'removed' | string;
  label: string;
};

export type ThesisCommentsOut = {
  thesis_version_id: number;
  version: number;
  comments: ThesisCommentItem[];
  label: string;
};

export type CommunityWrite<T> =
  | { ok: true; data: T }
  // code señala respuestas que no son un error a mostrar: p.ej.
  // USERNAME_REQUIRED abre el flujo guiado para elegir nombre público.
  | { ok: false; status: number | null; message: string; code?: string };

const GENERIC_ERROR = 'No se pudo completar la operación. Inténtalo de nuevo.';

async function writeError<T>(error: unknown): Promise<CommunityWrite<T>> {
  if (error instanceof ThesisInputError) {
    return { ok: false, status: error.statusCode, message: await error.localized() };
  }
  if (error instanceof AppError) {
    // 5xx y caídas del motor llevan ruta interna y texto en inglés: al
    // usuario solo le sirve el mensaje genérico, nunca ese detalle.
    if (error.statusCode >= 500 || error.code === 'EXTERNAL_API_ERROR') {
      return { ok: false, status: error.statusCode, message: GENERIC_ERROR };
    }
    // El motor re-lanza detalles de otros servicios (thesis_comments.py:140), a veces en inglés.
    const detail = error.message;
    return { ok: false, status: error.statusCode, message: detail ? await backendMessageForRequest(detail) : GENERIC_ERROR };
  }
  return { ok: false, status: null, message: GENERIC_ERROR };
}

export async function getThesisVotes(ticker: string): Promise<ThesisVotesSummary | null> {
  try {
    return await researchRequest<ThesisVotesSummary>(path(ticker, '/votes'), { timeoutMs: 8_000 });
  } catch {
    return null;
  }
}

export async function getThesisComments(ticker: string): Promise<ThesisCommentsOut | null> {
  try {
    return await researchRequest<ThesisCommentsOut>(path(ticker, '/comments'), { timeoutMs: 8_000 });
  } catch {
    return null;
  }
}

export async function castThesisVote(ticker: string): Promise<CommunityWrite<ThesisVotesSummary>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<ThesisVotesSummary>(path(ticker, '/vote'), { method: 'PUT' });
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}

export async function removeThesisVote(ticker: string): Promise<CommunityWrite<ThesisVotesSummary>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<ThesisVotesSummary>(path(ticker, '/vote'), { method: 'DELETE' });
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}

export async function createThesisComment(
  ticker: string,
  body: string,
): Promise<CommunityWrite<ThesisCommentItem>> {
  const user = await requireAuthenticatedUser();
  // Comentar exige nombre público (fase 3): enlaza los comentarios entre
  // empresas. Las cuentas antiguas sin él lo eligen en el flujo guiado que
  // abre el cliente con este código; no es un error a mostrar tal cual.
  // El voto NO lo exige, y editar o borrar un comentario propio anterior
  // tampoco: moderar lo propio ya escrito siempre debe ser posible.
  if (!user.username) {
    const t = await getT();
    return { ok: false, status: null, code: USERNAME_REQUIRED_CODE, message: t('ui.thesisCommunity.usernameNeeded') };
  }
  try {
    const data = await researchRequest<ThesisCommentItem>(path(ticker, '/comment'), {
      method: 'POST',
      body: jsonBody({ body: checkedText(body, 280) }),
    });
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}

export async function editThesisComment(
  ticker: string,
  body: string,
): Promise<CommunityWrite<ThesisCommentItem>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<ThesisCommentItem>(path(ticker, '/comment'), {
      method: 'PATCH',
      body: jsonBody({ body: checkedText(body, 280) }),
    });
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}

export async function deleteThesisComment(ticker: string): Promise<CommunityWrite<{ deleted: boolean }>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<{ deleted: boolean }>(path(ticker, '/comment'), { method: 'DELETE' });
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}

const REPORT_REASONS = ['spam', 'abuso', 'datos_falsos', 'datos_personales', 'promesa', 'otro'] as const;
export type ThesisReportReason = typeof REPORT_REASONS[number];

/** Cola de moderación: solo la ve el propietario (GLOBAL_ALERT_OWNER_USER_ID);
 * el backend responde 403 al resto y la página lo muestra tal cual. */
export type ThesisModerationItem = {
  id: number;
  body: string;
  company_id: number;
  hidden_reason: string | null;
  reports: Record<string, number>;
};

export async function getCommentReviewQueue(): Promise<CommunityWrite<ThesisModerationItem[]>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<{ hidden?: ThesisModerationItem[] }>('/api/thesis/comments/review', { timeoutMs: 8_000 });
    return { ok: true, data: Array.isArray(data?.hidden) ? data.hidden : [] };
  } catch (error) {
    return writeError(error);
  }
}

export async function moderateThesisComment(
  commentId: number,
  action: 'restore' | 'remove',
): Promise<CommunityWrite<{ id: number; status: string }>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<{ id: number; status: string }>(
      `/api/thesis/comments/${positiveId(commentId)}/moderate`,
      { method: 'POST', body: jsonBody({ action: checkedChoice(action, ['restore', 'remove']) }) },
    );
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}

export async function reportThesisComment(
  commentId: number,
  reason: ThesisReportReason,
): Promise<CommunityWrite<{ reported: boolean }>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<{ reported: boolean }>(
      `/api/thesis/comments/${positiveId(commentId)}/report`,
      { method: 'POST', body: jsonBody({ reason: checkedChoice(reason, REPORT_REASONS) }) },
    );
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}

/** Seguir al autor de un comentario. El backend resuelve la identidad desde la
 * fila del comentario y nunca la devuelve; errores 404/422/429 llegan ya en
 * español con su motivo (tope de 50 seguidos, 20 altas al día, uno mismo). */
export async function followCommentAuthor(
  commentId: number,
): Promise<CommunityWrite<{ followed: boolean; author?: string }>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<{ followed: boolean; author?: string }>(
      `/api/thesis/comments/${positiveId(commentId)}/follow`,
      { method: 'POST' },
    );
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}

/** Dejar de seguir: idempotente, el backend responde 200 aunque no hubiera follow. */
export async function unfollowCommentAuthor(commentId: number): Promise<CommunityWrite<{ followed: boolean }>> {
  await requireAuthenticatedUser();
  try {
    const data = await researchRequest<{ followed: boolean }>(
      `/api/thesis/comments/${positiveId(commentId)}/follow`,
      { method: 'DELETE' },
    );
    return { ok: true, data };
  } catch (error) {
    return writeError(error);
  }
}
