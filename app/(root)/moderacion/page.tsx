import type { Metadata } from 'next';
import { InfoTip } from '@/components/ui/info-tip';

import { CommunityCommentReview } from '@/components/research/CommunityCommentReview';
import { getUploadedCommentReview } from '@/lib/actions/community-comment-review.actions';
import { ThesisModerationQueue } from '@/components/research/ThesisModerationQueue';
import { getForumReview } from '@/lib/actions/company-forum.actions';
import { getCommentReviewQueue } from '@/lib/actions/thesis-community.actions';
import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageMetadata('ui.thesisModeration.title', 'ui.thesisModeration.description');
}

/**
 * Colas separadas de moderación de tesis y foro. Solo el propietario
 * (GLOBAL_ALERT_OWNER_USER_ID): el backend responde 403 al resto y aquí se
 * muestra su mensaje, sin redirigir ni ocultar la respuesta. Sin entrada en
 * el menú: el propietario la abre por URL (está en ROUTE_CATALOG, sección
 * sistema, para migas y buscador).
 */
export default async function ModerationPage() {
  const t = await getT();
  const queue = await getCommentReviewQueue();
  const [forum, uploaded] = queue.ok
    ? await Promise.all([getForumReview(), getUploadedCommentReview()])
    : [null, null];
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full max-w-2xl">
      <h1 className="flex items-center gap-1 text-xl font-semibold text-gray-50">{t('ui.thesisModeration.title')}<InfoTip label={t('ui.thesisModeration.title')}><p>{t('ui.thesisModeration.description')}</p></InfoTip></h1>
      <div className="mt-4">
        {queue.ok ? (
          <>
            <h2 className="mb-2 text-base font-semibold text-gray-100">{t('research.forum.theses')}</h2>
            <ThesisModerationQueue items={queue.data} />
          </>
        ) : (
          <p role="alert" className="text-sm text-red-300" data-testid="thesis-moderation-forbidden">{queue.message}</p>
        )}
      </div>
      {uploaded && <CommunityCommentReview initial={uploaded} />}
      {forum && <section className="mt-6 border-t border-gray-800 pt-4">
        <h2 className="mb-2 text-base font-semibold text-gray-100">{t('research.forum.review')}</h2>
        {forum.ok ? <>
          <ThesisModerationQueue items={forum.data.items} forum />
          {forum.data.more && <a className="inline-flex min-h-11 items-center text-teal-300" href="/moderacion">{t('research.forum.moreReview')}</a>}
        </> : <p role="alert" className="text-sm text-red-300">{forum.message}</p>}
      </section>}
    </main>
  );
}
