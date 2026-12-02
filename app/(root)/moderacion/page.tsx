import type { Metadata } from 'next';

import { ThesisModerationQueue } from '@/components/research/ThesisModerationQueue';
import { getCommentReviewQueue } from '@/lib/actions/thesis-community.actions';
import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageMetadata('ui.thesisModeration.title', 'ui.thesisModeration.description');
}

/**
 * Cola de moderación de comentarios de tesis. Solo el propietario
 * (GLOBAL_ALERT_OWNER_USER_ID): el backend responde 403 al resto y aquí se
 * muestra su mensaje, sin redirigir ni ocultar la respuesta. Sin entrada en
 * el menú: el propietario la abre por URL (está en ROUTE_CATALOG, sección
 * sistema, para migas y buscador).
 */
export default async function ModerationPage() {
  const t = await getT();
  const queue = await getCommentReviewQueue();
  return (
    <main className="mx-auto w-full max-w-2xl px-4 py-6">
      <h1 className="text-xl font-semibold text-gray-50">{t('ui.thesisModeration.title')}</h1>
      <p className="mt-1 text-sm text-gray-400">{t('ui.thesisModeration.description')}</p>
      <div className="mt-4">
        {queue.ok ? (
          <ThesisModerationQueue items={queue.data} />
        ) : (
          <p role="alert" className="text-sm text-red-300" data-testid="thesis-moderation-forbidden">{queue.message}</p>
        )}
      </div>
    </main>
  );
}
