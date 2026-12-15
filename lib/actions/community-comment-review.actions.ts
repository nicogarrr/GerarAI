'use server';

import { revalidatePath } from 'next/cache';
import type { CommunityWrite } from '@/lib/actions/thesis-community.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getT } from '@/lib/i18n/server';
import { jsonBody, researchRequest } from '@/lib/research/client';
import {
  REPORT_REASONS, type ReportReason, type ReviewAction, type ReviewPage, type ReviewState,
} from '@/lib/research/community-comment-review';
import type { components } from '@/lib/research/openapi.generated';
import { checkedChoice, positiveId } from '@/lib/research/thesis-social-input';
import { AppError } from '@/lib/types/errors';

// No son los comentarios de /api/thesis ni los del foro. El motor comprueba
// publicación, autor, cuota y permiso de moderación en cada petición.
const BASE = '/api/community-theses';
const QUEUE = BASE + '/moderation/comments';
const REQUEST = { timeoutMs: 8_000, retryOnTimeout: false, retryOnRateLimit: false };

async function run<T>(task: () => Promise<T>, reporting = false): Promise<CommunityWrite<T>> {
  await requireAuthenticatedUser();
  try {
    return { ok: true, data: await task() };
  } catch (error) {
    const t = await getT();
    const status = error instanceof AppError ? error.statusCode : null;
    const message = status === 401 ? t('ui.thesisCommunity.signIn')
      : status === 403 ? t('ui.thesisModeration.denied')
      : status === 404 ? t('ui.thesisCommunity.followNotFound')
      : status === 429 ? t(reporting ? 'ui.thesisModeration.reportLimit' : 'ui.rateLimit.title')
      : t('ui.rootError.unexpected');
    return { ok: false, status, message };
  }
}

export async function reportUploadedComment(publicationId: number, commentId: number, reason: ReportReason) {
  return run(async () => {
    const path = `${BASE}/${positiveId(publicationId)}/comments/${positiveId(commentId)}/report`;
    const result = await researchRequest<components['schemas']['CommunityCommentReportedOut']>(path, {
      ...REQUEST, method: 'POST', body: jsonBody({ reason: checkedChoice(reason, REPORT_REASONS) }),
    });
    if (result?.reported !== true) throw new Error('Invalid report result');
    return { reported: true };
  }, true);
}

export async function getUploadedCommentReview(state: ReviewState = 'pending', afterId = 0) {
  return run<ReviewPage>(async () => {
    const cursor = afterId === 0 ? 0 : positiveId(afterId);
    checkedChoice(state, ['pending', 'removed']);
    const page = await researchRequest<ReviewPage>(
      `${QUEUE}?state=${state}&after_id=${cursor}&limit=25`, { ...REQUEST, cache: 'no-store' },
    );
    // No presentar un contrato incompleto, filas de la otra cola o una
    // página que se repite como si fueran datos de moderación utilizables.
    if (!Array.isArray(page?.items)) throw new Error('Invalid review queue');
    let previous = cursor;
    const items = page.items.map(({ id, publication_id, body, created_at, reports, status }) => {
      if (positiveId(id) <= previous || status !== (state === 'pending' ? 'visible' : 'removed')
        || typeof body !== 'string' || !body.trim() || typeof created_at !== 'string'
        || !reports || typeof reports !== 'object' || Array.isArray(reports)
        || Object.values(reports).some(count => !Number.isSafeInteger(count) || count < 0)) {
        throw new Error('Invalid review item');
      }
      previous = id;
      return { id, publication_id: positiveId(publication_id), body, created_at, reports, status };
    });
    if (page.next_after_id !== null && (!items.length || page.next_after_id !== previous)) {
      throw new Error('Invalid review cursor');
    }
    return { items, next_after_id: page.next_after_id };
  });
}

export async function decideUploadedComment(commentId: number, action: ReviewAction) {
  return run(async () => {
    const result = await researchRequest<components['schemas']['CommunityCommentModeratedOut']>(
      `${QUEUE}/${positiveId(commentId)}`, {
        ...REQUEST, method: 'POST', body: jsonBody({ action: checkedChoice(action, ['restore', 'remove']) }),
      },
    );
    if (result?.id !== commentId || result.status !== (action === 'remove' ? 'removed' : 'visible')) {
      throw new Error('Invalid moderation result');
    }
    revalidatePath('/comunidad');
    return { id: result.id, status: result.status };
  });
}
