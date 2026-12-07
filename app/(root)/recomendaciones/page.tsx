import type { Metadata } from 'next';
import { getRecommendation } from '@/lib/actions/recommendations.actions';
import type { Recommendation } from '@/lib/research/recommendations';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return {
    title: t('recommendations.page.title'),
    description: t('recommendations.page.metaDescription'),
  };
}

function formatPct(value: number): string {
  return new Intl.NumberFormat('es-ES', { style: 'percent', maximumFractionDigits: 1 }).format(value);
}

export default async function RecomendacionesPage({
  searchParams,
}: {
  searchParams: Promise<{ ticker?: string }>;
}) {
  const t = await getT();
  const { ticker } = await searchParams;
  const clean = (ticker ?? '').trim().toUpperCase();

  let recommendation: Recommendation | null = null;
  let error: 'notFound' | 'load' | null = null;
  if (clean) {
    try {
      recommendation = await getRecommendation(clean);
    } catch (cause) {
      // Un fallo de lectura no prueba que el motor esté caído: se muestra el
      // error y se deja reintentar, sin inventar una recomendación.
      error = cause instanceof AppError && cause.statusCode === 404 ? 'notFound' : 'load';
    }
  }

  const verdictLabel =
    recommendation?.verdict === 'estudiar'
      ? t('recommendations.verdict.estudiar')
      : recommendation?.verdict === 'vigilar'
        ? t('recommendations.verdict.vigilar')
        : recommendation?.verdict === 'no_prioritaria'
          ? t('recommendations.verdict.no_prioritaria')
          : t('recommendations.verdict.sin_base');

  return (
    <main className="mx-auto max-w-3xl space-y-6 px-4 py-8">
      <h1 className="text-2xl font-semibold">{t('recommendations.page.title')}</h1>
      <p className="text-sm text-muted-foreground">{t('recommendations.page.metaDescription')}</p>
      <p className="text-sm font-medium">{t('recommendations.disclaimer')}</p>
      <form method="get" className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1 text-sm">
          {t('recommendations.form.label')}
          <input
            name="ticker"
            defaultValue={clean}
            placeholder={t('recommendations.form.placeholder')}
            className="rounded border px-2 py-1 uppercase"
            autoComplete="off"
          />
        </label>
        <button type="submit" className="rounded border px-3 py-1 text-sm">
          {t('recommendations.form.submit')}
        </button>
      </form>

      {!clean && <p className="text-sm">{t('recommendations.empty')}</p>}
      {error === 'notFound' && <p className="text-sm">{t('recommendations.notFound')}</p>}
      {error === 'load' && <p className="text-sm">{t('recommendations.loadError')}</p>}

      {recommendation && (
        <article className="space-y-4 rounded border p-4">
          <h2 className="text-xl font-semibold">
            {recommendation.ticker} — {verdictLabel}
          </h2>
          <p className="text-sm">{recommendation.what}</p>
          <p className="text-sm">
            {recommendation.score !== null
              ? t('recommendations.score', { score: recommendation.score })
              : t('recommendations.noFairValue')}
            {' · '}
            {t('recommendations.confidence', { value: formatPct(recommendation.confidence) })}
            {' · '}
            {recommendation.upside_pct !== null
              ? t('recommendations.upside', { value: formatPct(recommendation.upside_pct) })
              : t('recommendations.noUpside')}
          </p>
          {recommendation.fair_value?.value !== null && recommendation.fair_value?.value !== undefined && (
            <p className="text-sm">
              {t('recommendations.fairValue', {
                value: recommendation.fair_value.value,
                currency: recommendation.fair_value.currency ?? '',
              })}
            </p>
          )}
          {recommendation.price !== null && (
            <p className="text-sm">{t('recommendations.price', { value: recommendation.price })}</p>
          )}

          <section>
            <h3 className="font-medium">{t('recommendations.sections.why')}</h3>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {recommendation.why.map((line, index) => (
                <li key={index}>{line}</li>
              ))}
            </ul>
          </section>

          <section>
            <h3 className="font-medium">{t('recommendations.sections.risks')}</h3>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {recommendation.risks.map((line, index) => (
                <li key={index}>{line}</li>
              ))}
            </ul>
          </section>

          <section>
            <h3 className="font-medium">{t('recommendations.sections.invalidators')}</h3>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {recommendation.invalidators.map((line, index) => (
                <li key={index}>{line}</li>
              ))}
            </ul>
          </section>

          <section>
            <h3 className="font-medium">{t('recommendations.sections.sources')}</h3>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {recommendation.sources.map((source, index) => (
                <li key={index}>
                  {source.label}
                  {source.detail ? ` — ${source.detail}` : ''}
                  {source.url ? (
                    <>
                      {' '}
                      <a href={source.url} target="_blank" rel="noreferrer" className="underline">
                        {source.url}
                      </a>
                    </>
                  ) : null}
                </li>
              ))}
            </ul>
          </section>

          {recommendation.missing_data.length > 0 && (
            <section>
              <h3 className="font-medium">{t('recommendations.sections.missing')}</h3>
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {recommendation.missing_data.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ul>
            </section>
          )}

          {recommendation.disabled_sources.length > 0 && (
            <section>
              <h3 className="font-medium">{t('recommendations.sections.disabled')}</h3>
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {recommendation.disabled_sources.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ul>
            </section>
          )}

          <p className="text-sm font-medium">{t('recommendations.disclaimer')}</p>
          <p className="text-sm">{t('recommendations.notAnOrder')}</p>
        </article>
      )}
    </main>
  );
}
