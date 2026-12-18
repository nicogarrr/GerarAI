'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { ThesisInputError, checkedChoice, checkedText, positiveId, thesisPath as path } from '@/lib/research/thesis-social-input';
import { AppError } from '@/lib/types/errors';
import type { CommunityWrite } from '@/lib/actions/thesis-community.actions';

/**
 * Social de tesis: colecciones, seguir actualizaciones con notificaciones,
 * fork a borrador propio, propuestas de mejora y likes de comentarios.
 * Comentarios, voto «me sirve» y seguir autores viven en
 * thesis-community.actions; se valida la forma de entrada y el motor
 * aplica las reglas de negocio.
 */

export type ThesisCollectionItem = {
  company_id: number;
  ticker: string;
  saved_version: number;
  thesis_version_id: number | null;
  created_at: string;
};

export type ThesisCollection = {
  id: number;
  name: string;
  description: string;
  visibility: 'private' | 'public' | string;
  author: string | null;
  mine: boolean;
  items: ThesisCollectionItem[];
  created_at: string;
};

export type ThesisSocialNotification = {
  id: number;
  kind: string;
  title: string;
  body: string;
  ticker: string | null;
  forum_post_id?: number | null;
  thesis_version_id: number | null;
  read: boolean;
  created_at: string;
};

export type ThesisProposal = {
  id: number;
  author: string;
  title: string;
  body: string;
  section_key: string | null;
  status: 'pending' | 'accepted' | 'rejected' | string;
  decision_note: string;
  mine: boolean;
  can_decide: boolean;
  created_at: string;
  decided_at: string | null;
};

export type ThesisSocialHistoryRow = {
  thesis_version_id: number;
  version: number;
  rating: string;
  created_at: string;
  votes: number;
  comments: number;
  forks: number;
  proposals: number;
  current: boolean;
};

export type ThesisSocialState = {
  ticker: string;
  thesis_version_id: number;
  version: number;
  subscribed: boolean;
  collections: { id: number; name: string; visibility: string; contains: boolean }[];
  fork: { fork_thesis_version_id: number; source_version: number } | null;
  proposals: ThesisProposal[];
  history: ThesisSocialHistoryRow[];
};

export type ThesisSocialOverview = {
  collections: ThesisCollection[];
  public_collections: ThesisCollection[];
  unread: number;
  notifications: ThesisSocialNotification[];
  subscriptions: { ticker: string; company_id: number; baseline_version: number; created_at: string }[];
};

const GENERIC_ERROR = 'No se pudo completar la operación. Inténtalo de nuevo.';

async function writeError<T>(error: unknown): Promise<CommunityWrite<T>> {
  if (error instanceof ThesisInputError) {
    return { ok: false, status: error.statusCode, message: await error.localized() };
  }
  if (error instanceof AppError) {
    if (error.statusCode >= 500 || error.code === 'EXTERNAL_API_ERROR') {
      return { ok: false, status: error.statusCode, message: GENERIC_ERROR };
    }
    const detail = error.message;
    return { ok: false, status: error.statusCode, message: detail ? await backendMessageForRequest(detail) : GENERIC_ERROR };
  }
  return { ok: false, status: null, message: GENERIC_ERROR };
}

async function write<T>(call: () => Promise<T>): Promise<CommunityWrite<T>> {
  await requireAuthenticatedUser();
  try {
    return { ok: true, data: await call() };
  } catch (error) {
    return writeError(error);
  }
}

export async function getThesisSocialState(ticker: string): Promise<ThesisSocialState | null> {
  try {
    return await researchRequest<ThesisSocialState>(path(ticker, '/social'), { timeoutMs: 8_000, retryOnTimeout: false });
  } catch {
    return null;
  }
}

export async function getThesisSocialOverview(): Promise<ThesisSocialOverview | null> {
  try {
    return await researchRequest<ThesisSocialOverview>('/api/thesis/social/overview', { timeoutMs: 8_000, retryOnTimeout: false });
  } catch {
    return null;
  }
}

export async function createThesisCollection(
  name: string,
  description: string,
  visibility: 'private' | 'public',
): Promise<CommunityWrite<ThesisCollection>> {
  return write(() => researchRequest<ThesisCollection>('/api/thesis/social/collections', {
    method: 'POST',
    body: jsonBody({
      name: checkedText(name, 80),
      description: checkedText(description, 280, true),
      visibility: checkedChoice(visibility, ['private', 'public']),
    }),
  }));
}

export async function deleteThesisCollection(collectionId: number): Promise<CommunityWrite<{ deleted: boolean; id: number }>> {
  return write(() => researchRequest<{ deleted: boolean; id: number }>(
    `/api/thesis/social/collections/${positiveId(collectionId)}`,
    { method: 'DELETE' },
  ));
}

export async function addThesisToCollection(ticker: string, collectionId: number): Promise<CommunityWrite<ThesisCollection>> {
  return write(() => researchRequest<ThesisCollection>(path(ticker, '/social/collection-item'), {
    method: 'POST',
    body: jsonBody({ collection_id: positiveId(collectionId) }),
  }));
}

export async function removeThesisFromCollection(ticker: string, collectionId: number): Promise<CommunityWrite<ThesisCollection>> {
  return write(() => researchRequest<ThesisCollection>(
    path(ticker, `/social/collection-item/${positiveId(collectionId)}`),
    { method: 'DELETE' },
  ));
}

export async function subscribeThesisUpdates(ticker: string): Promise<CommunityWrite<{ subscribed: boolean; ticker: string; version: number }>> {
  return write(() => researchRequest<{ subscribed: boolean; ticker: string; version: number }>(
    path(ticker, '/social/subscription'),
    { method: 'PUT' },
  ));
}

export async function unsubscribeThesisUpdates(ticker: string): Promise<CommunityWrite<{ subscribed: boolean; ticker: string }>> {
  return write(() => researchRequest<{ subscribed: boolean; ticker: string }>(
    path(ticker, '/social/subscription'),
    { method: 'DELETE' },
  ));
}

export async function forkThesis(ticker: string): Promise<CommunityWrite<{
  forked: boolean; already: boolean; ticker: string; source_version: number;
  fork_thesis_version_id: number; fork_version?: number; status?: string;
}>> {
  return write(() => researchRequest(path(ticker, '/social/fork'), { method: 'POST' }));
}

export async function createThesisProposal(
  ticker: string,
  title: string,
  body: string,
): Promise<CommunityWrite<ThesisProposal>> {
  return write(() => researchRequest<ThesisProposal>(path(ticker, '/social/proposals'), {
    method: 'POST',
    body: jsonBody({ title: checkedText(title, 120), body: checkedText(body, 2000) }),
  }));
}

export async function decideThesisProposal(
  proposalId: number,
  action: 'accept' | 'reject',
  note: string,
): Promise<CommunityWrite<ThesisProposal>> {
  return write(() => researchRequest<ThesisProposal>(
    `/api/thesis/proposals/${positiveId(proposalId)}/decision`,
    {
      method: 'POST',
      body: jsonBody({ action: checkedChoice(action, ['accept', 'reject']), note: checkedText(note, 500, true) }),
    },
  ));
}

export async function toggleThesisCommentLike(commentId: number): Promise<CommunityWrite<{
  comment_id: number; liked: boolean; like_count: number;
}>> {
  return write(() => researchRequest<{ comment_id: number; liked: boolean; like_count: number }>(
    `/api/thesis/comments/${positiveId(commentId)}/like`,
    { method: 'POST' },
  ));
}

export async function markThesisNotificationsRead(): Promise<CommunityWrite<{ marked_read: number }>> {
  return write(() => researchRequest<{ marked_read: number }>(
    '/api/thesis/social/notifications/read',
    { method: 'POST' },
  ));
}
