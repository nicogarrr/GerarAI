import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatGeneratedDate } from '@/lib/format';
import { claimFreshnessStateKey, type ClaimFreshnessResponse } from '@/lib/research/claim-freshness';

/**
 * Frescura de las afirmaciones vivas (GET /api/companies/{ticker}/claim-freshness).
 * Resumen de conteos y lista con las que necesitan revision primero
 * (caducadas o nunca revisadas): afirmacion, antiguedad en dias y ultima
 * revision (o nunca). La antiguedad no juzga si la afirmacion es cierta.
 */
export function ClaimFreshnessPanel({ data, locale = DEFAULT_LOCALE }: { data: ClaimFreshnessResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!data || data.claims.length === 0) {
    return (
      <div>
        <p className="text-sm text-gray-400">{t('research.claimFreshness.noData')}</p>
        {data?.note ? <p className="mt-3 text-xs leading-5 text-gray-400">{data.note}</p> : null}
      </div>
    );
  }
  const needsReview = data.claims.filter((claim) => claim.state !== 'al_dia');
  const fresh = data.claims.filter((claim) => claim.state === 'al_dia');
  const renderClaim = (claim: (typeof data.claims)[number]) => (
    <li key={claim.claim_id} className="rounded-lg border border-gray-800 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <span className="min-w-0 break-words text-sm text-gray-200">{claim.statement}</span>
        <span
          className={
            claim.state === 'al_dia'
              ? 'shrink-0 rounded-full bg-teal-950/60 px-2 py-0.5 text-xs text-teal-300'
              : 'shrink-0 rounded-full bg-amber-950/60 px-2 py-0.5 text-xs text-amber-300'
          }
        >
          {t(claimFreshnessStateKey(claim.state))}
        </span>
      </div>
      <p className="mt-1 text-xs text-gray-400">
        {t('research.claimFreshness.age', { days: claim.age_days })}
        {claim.age_basis === 'created_at' ? ` (${t('research.claimFreshness.ageBasisCreated')})` : ''}
        {claim.last_reviewed_at
          ? ` · ${t('research.claimFreshness.lastReviewed', { date: formatGeneratedDate(claim.last_reviewed_at, undefined, locale) ?? '' })}`
          : ` · ${t('research.claimFreshness.neverReviewed')}`}
      </p>
    </li>
  );
  return (
    <div>
      <p className="text-sm text-gray-300">
        {t('research.claimFreshness.summary', { fresh: data.counts.al_dia, stale: data.counts.caducada, never: data.counts.nunca_revisada })}
      </p>
      {data.needs_review > 0 ? (
        <p className="mt-1 text-sm text-amber-300/90">{t('research.claimFreshness.needsReview', { count: data.needs_review })}</p>
      ) : null}
      {needsReview.length > 0 ? <ul className="mt-3 space-y-3">{needsReview.map(renderClaim)}</ul> : null}
      {fresh.length > 0 ? <ul className="mt-3 space-y-3">{fresh.map(renderClaim)}</ul> : null}
      <p className="mt-3 text-xs leading-5 text-gray-400">{data.note}</p>
    </div>
  );
}
