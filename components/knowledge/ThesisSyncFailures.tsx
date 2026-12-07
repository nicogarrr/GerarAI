import { MutationForm } from '@/components/forms/MutationForm';
import { Button } from '@/components/ui/button';
import { formatDate } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import { retryThesisKnowledgeSync, type KnowledgeProcessingJob } from '@/lib/actions/research-tools.actions';

type ThesisSyncFailuresProps = {
  jobs: KnowledgeProcessingJob[];
  locale: Locale;
  t: TranslateFn;
};

/**
 * Panel de sincronizaciones tesis -> Biblioteca fallidas (W-G7).
 *
 * El fallo nunca rompe la aprobación: la tesis queda publicada y solo
 * falta su copia en la biblioteca. Cada fila muestra qué tesis, cuándo
 * falló y por qué (solo el tipo de error, sin internos), con reintento.
 * Sin fallidas no se pinta nada.
 */
export function ThesisSyncFailures({ jobs, locale, t }: ThesisSyncFailuresProps) {
  if (!jobs.length) return null;
  return (
    <section className="rounded-xl border border-red-900/60 bg-red-950/10 p-4 text-sm text-red-100">
      <div className="font-semibold">{t('knowledge.thesisSyncTitle')}</div>
      <p className="mt-1 text-xs text-red-200/80">{t('knowledge.thesisSyncDescription')}</p>
      <ul className="mt-3 grid gap-2">
        {jobs.map((job) => {
          const result = (job.result ?? {}) as Record<string, unknown>;
          const ticker = typeof result.ticker === 'string' ? result.ticker : null;
          const version = typeof result.thesis_version === 'number' ? result.thesis_version : null;
          // Texto aparte del literal: el literal ` · ${t(...error...)}` lo
          // contaba el ratchet de check-i18n como español escrito a mano
          // (la palabra «error» del JS dentro de la plantilla).
          const errorText = job.error ? t('knowledge.thesisSyncError', { error: job.error }) : null;
          return (
            <li className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-900/40 bg-surface-2/40 p-3" key={job.id}>
              <div className="min-w-0">
                <div className="font-medium text-gray-200">
                  {ticker && version !== null
                    ? t('knowledge.thesisSyncJob', { ticker, version })
                    : t('knowledge.jobTask', { id: job.id })}
                </div>
                <div className="mt-1 text-xs text-gray-500">
                  {formatDate(job.created_at, undefined, undefined, locale)}
                  {errorText ? <> · {errorText}</> : null}
                </div>
              </div>
              <MutationForm
                aria-label={t('knowledge.thesisSyncRetryAria', { id: job.id })}
                action={retryThesisKnowledgeSync.bind(null, job.id)}
                successMessage={t('knowledge.thesisSyncRetried')}
              >
                <Button size="sm" type="submit" variant="outline">{t('knowledge.thesisSyncRetry')}</Button>
              </MutationForm>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
