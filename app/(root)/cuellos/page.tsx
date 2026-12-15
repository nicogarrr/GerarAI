import type { Metadata } from 'next';
import { InfoTip } from '@/components/ui/info-tip';
import Link from 'next/link';
import { ExternalLink } from 'lucide-react';

import BackendOffline from '@/components/system/BackendOffline';
import { MutationForm } from '@/components/forms/MutationForm';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
  getBottleneckDiscoveries,
  getBottlenecks,
  runBottleneckDiscovery,
  type DiscoveryView,
} from '@/lib/actions/bottlenecks.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { BOTTLENECK_TO_THEMES, basketName, bottleneckThemeName } from '@/lib/market/theme-bottleneck-map';
import type { Formatters } from '@/lib/format';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import type { Locale } from '@/lib/i18n/locale';
import { bottleneckReasoningText, bottleneckText } from '@/lib/research/bottleneck-text';
import { isStaleSignal, staleHypothesisAgeDays } from '@/lib/research/bottleneck-freshness';
import type { TranslateFn } from '@/lib/i18n/translate';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('bottlenecks.page.metaTitle', 'bottlenecks.page.metaDescription');
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

const PAGE_SIZE = 20;

type PageProps = { searchParams: Promise<{ pagina?: string | string[] }> };

function parsePage(raw: string | string[] | undefined): number {
  const value = Array.isArray(raw) ? raw[0] : raw;
  const page = Number(value);
  return Number.isInteger(page) && page >= 1 ? page : 1;
}

function SignalCard({ signal, minSources, t, fmt, today }: { signal: Awaited<ReturnType<typeof getBottlenecks>>['signals'][number]; minSources: number; t: TranslateFn; fmt: Formatters; today: Date }) {
  const detected = signal.status === 'detectado';
  // Detectado por fuentes pero sin señal reciente: no es escasez vigente.
  const stale = detected && isStaleSignal(signal.last_seen, today);
  return (
    <li className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5 transition-colors hover:border-gray-600/80">
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-sm font-semibold tracking-tight text-gray-100">{bottleneckThemeName(signal.theme, t)}</h2>
        {detected ? (
          <span className={stale
            ? 'rounded-full border border-gray-700/60 bg-surface-1 px-2.5 py-0.5 text-xs font-semibold uppercase text-gray-400'
            : 'rounded-full border border-teal-500/40 bg-teal-400/15 px-2.5 py-0.5 text-xs font-semibold uppercase text-teal-300'}>
            {stale ? t('bottlenecks.page.detectedStale') : t('bottlenecks.page.detected')}
          </span>
        ) : (
          <span className="rounded-full border border-gray-700/60 bg-surface-2 px-2.5 py-0.5 text-xs font-semibold uppercase text-gray-500">
            {fmt.na}
          </span>
        )}
      </div>
      <p className="mt-3 text-xs text-gray-400">
        {detected
          ? t('bottlenecks.page.sourcesDetected', { n: signal.n_sources, date: fmt.formatUserDate(signal.last_seen) })
          : /* Puede haber evidencias enlazables y aun asi N/D: el umbral cuenta
               FUENTES independientes, no evidencias (Tester 6: 2 evidencias de
               un mismo editor no detectan). El contador lo hace visible. */
            t('bottlenecks.page.sourcesShort', { n: signal.n_sources, min: minSources })}
      </p>
      {signal.evidence?.length ? (
        <details className="mt-3 text-xs">
          <summary className="min-h-11 cursor-pointer py-3 text-teal-300">{t('bottlenecks.page.showEvidence', { n: signal.evidence.length })}</summary>
          <ul className="mt-2 space-y-2">
            {signal.evidence.map((item) => (
              <li key={item.id}>
                {item.status === 'verificada' && item.url ? (
                  <a className="inline-flex min-h-11 min-w-0 items-center break-all text-teal-300 underline" href={item.url} rel="noopener noreferrer" target="_blank">
                    {item.title ?? item.url}
                  </a>
                ) : <span className="text-gray-500">{item.title ?? t('bottlenecks.page.evidenceUnavailable')} · {t('bottlenecks.page.noVerifiableLink')}</span>}
                {' '}<span className="text-gray-500">· {item.date ? fmt.formatUserDate(item.date) : t('bottlenecks.page.evidenceNoDate')}</span>
              </li>
            ))}
          </ul>
        </details>
      ) : detected ? <p className="mt-2 text-xs text-gray-500">{t('bottlenecks.page.evidenceNotQueryable')}</p> : null}
      {BOTTLENECK_TO_THEMES[signal.theme]?.length ? (
        <p className="mt-3 border-t border-gray-700/40 pt-2 text-xs text-gray-400">
          {t('bottlenecks.page.relatedThemes')}{' '}
          <Link className="inline-flex min-h-11 min-w-11 items-center text-teal-300 underline hover:text-teal-200" href="/temas">
            {BOTTLENECK_TO_THEMES[signal.theme].map((theme) => basketName(theme.id, theme.name, t)).join(' · ')}
          </Link>
        </p>
      ) : null}
    </li>
  );
}

/** Centinela del contrato del backend (bottleneck_discovery_service.NO_DATA):
 *  ticker sin identificar. Es un valor de datos, no el «N/D» visible (que va
 *  por fmt.na con el idioma activo). */
const BACKEND_UNKNOWN_TICKER = 'N/D';

function DiscoveryCard({ item, t, fmt, locale, today }: { item: DiscoveryView; t: TranslateFn; fmt: Formatters; locale: Locale; today: Date }) {
  const known = item.ticker !== BACKEND_UNKNOWN_TICKER;
  return (
    <li className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5 transition-colors hover:border-gray-600/80">
      <div className="flex flex-wrap items-center gap-2">
        {known ? (
          <Link
            className="inline-flex min-h-11 min-w-11 items-center text-base font-semibold text-teal-300 hover:text-teal-200"
            href={`/research/${item.ticker}`}
          >
            {item.ticker}
          </Link>
        ) : (
          <span className="text-base font-semibold text-gray-300">{t('bottlenecks.page.unidentified')}</span>
        )}
        <span className="text-xs text-gray-500">{bottleneckThemeName(item.theme, t)}</span>
        <Badge className="border-gray-600/50 text-gray-400" variant="outline">
          {bottleneckText(item.label, locale)}
        </Badge>
        {!item.theme_detected ? (
          <Badge className="border-gray-600 text-gray-400" variant="outline">
            {t('bottlenecks.page.themeNoLongerDetected')}
          </Badge>
        ) : null}
        {item.in_portfolio ? (
          <Badge className="border-teal-500/50 text-teal-300" variant="outline">
            {t('bottlenecks.page.inPortfolio')}
          </Badge>
        ) : null}
        {item.in_watchlist ? (
          <Badge className="border-sky-500/50 text-sky-300" variant="outline">
            {t('bottlenecks.page.inWatchlist')}
          </Badge>
        ) : null}
        {item.recent_insider_activity ? (
          <Badge className="border-violet-400/60 text-violet-200" variant="outline">
            {t('bottlenecks.page.insiderActivity')}
          </Badge>
        ) : null}
      </div>
      <p className="mt-2 text-sm leading-relaxed text-gray-300">{bottleneckReasoningText(item.reasoning, locale)}</p>
      {item.evidence.length > 0 ? (
        <ul className="mt-3 space-y-1 border-t border-gray-700/40 pt-2">
          {item.evidence.map((evidence) => (
            <li className="flex items-center gap-1.5 text-xs" key={evidence.id}>
              {evidence.status === 'verificada' && evidence.url ? (
                <a
                  className="inline-flex min-h-11 min-w-0 items-center gap-1 break-all text-teal-300 underline hover:text-teal-200"
                  href={evidence.url}
                  rel="noopener noreferrer"
                  target="_blank"
                >
                  {evidence.title ?? evidence.url}
                  <ExternalLink aria-hidden="true" className="h-3 w-3" />
                </a>
              ) : (
                <span className="text-gray-500">
                  {evidence.title ?? t('bottlenecks.page.evidence')} · {fmt.na}
                </span>
              )}
              <span className="text-gray-500">· {evidence.date ? fmt.formatUserDate(evidence.date) : t('bottlenecks.page.evidenceNoDate')}</span>
            </li>
          ))}
        </ul>
      ) : null}
      <p className="mt-3 text-xs text-gray-500">
        {t('bottlenecks.page.discoveryMeta', { date: fmt.formatUserDate(item.created_at) })}{' '}
        {item.theme_last_seen ? fmt.formatUserDate(item.theme_last_seen) : fmt.na}
      </p>
<<<<<<< /tmp/rescate-9228/main/app/(root)/cuellos/page.tsx
      {/* Hipótesis de meses atrás con señales recientes: se declara la
          distancia, no se presenta como lectura actual. */}
      {item.theme_last_seen
        && Date.parse(item.theme_last_seen) - Date.parse(item.created_at) > 30 * 24 * 3600 * 1000 ? (
          <p role="status" className="mt-1 text-xs font-medium text-gray-400">{t('bottlenecks.page.staleHypothesis')}</p>
        ) : null}
=======
      {/* Hipótesis antigua por su propia edad (antes solo avisaba si la
          señal del tema era mucho más reciente que ella: con la señal
          también vieja, una hipótesis de octubre pasaba por actual). */}
      {(() => {
        const age = staleHypothesisAgeDays(item.created_at, today);
        return age !== null ? (
          <p role="status" className="mt-1 text-xs font-medium text-gray-400">
            {t('bottlenecks.page.staleHypothesis', { days: fmt.formatNumber(age, { maximumFractionDigits: 0 }) })}
          </p>
        ) : null;
      })()}
>>>>>>> /tmp/rescate-9228/head/app/(root)/cuellos/page.tsx
    </li>
  );
}

export default async function CuellosPage({ searchParams }: PageProps) {
  const page = parsePage((await searchParams).pagina);
  const [t, fmt, locale] = await Promise.all([getT(), getFormat(), getLocale()]);
  let bottlenecks: Awaited<ReturnType<typeof getBottlenecks>>;
  let discoveries: Awaited<ReturnType<typeof getBottleneckDiscoveries>>;
  try {
    [bottlenecks, discoveries] = await Promise.all([
      getBottlenecks(),
      getBottleneckDiscoveries((page - 1) * PAGE_SIZE, PAGE_SIZE),
    ]);
  } catch (error) {
    if (isBackendUnavailableError(error)) {
      return <BackendOffline feature={t('bottlenecks.page.title')} retryHref="/cuellos" />;
    }
    throw error;
  }

  const today = new Date();
  const detectedSignals = bottlenecks.signals.filter((signal) => signal.status === 'detectado');
  const staleDetectedCount = detectedSignals.filter((signal) => isStaleSignal(signal.last_seen, today)).length;
  // El resumen cuenta escasez vigente; la detectada antigua va aparte para
  // que los conteos cuadren con las tarjetas (vigentes + antiguas = detectadas).
  const detectedCount = detectedSignals.length - staleDetectedCount;
  const isShared = (bottlenecks as { scope?: 'tenant' | 'shared' }).scope === 'shared';
  const totalPages = Math.max(1, Math.ceil(discoveries.total / PAGE_SIZE));
  const pageHref = (target: number) => (target <= 1 ? '/cuellos' : `/cuellos?pagina=${target}`);

  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
      <header className="border-b border-gray-700/50 pb-5">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="flex items-center gap-1 text-3xl font-bold tracking-tight text-gray-100">{t('bottlenecks.page.title')}{isShared ? <InfoTip label={t('bottlenecks.page.title')}><p>{t('bottlenecks.page.sharedHint')}</p></InfoTip> : null}</h1>
          {isShared ? (
            <Badge
              variant="outline"
              className="border-teal-500/40 bg-teal-500/10 text-teal-200"
              data-testid="bottlenecks-shared-badge"
            >
              {t('bottlenecks.page.sharedBadge')}
            </Badge>
          ) : null}
        </div>
        <p className="mt-1.5 text-sm text-gray-400">
          {t('bottlenecks.page.summary', { detected: detectedCount, total: bottlenecks.signals.length })}
          {staleDetectedCount > 0 ? ` ${t('bottlenecks.page.summaryStale', { stale: staleDetectedCount })}` : ''}
        </p>
      </header>

      <section aria-label={t('bottlenecks.page.signalsAria')}>
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {bottlenecks.signals.map((signal) => (
            <SignalCard key={signal.theme} signal={signal} minSources={bottlenecks.min_sources} t={t} fmt={fmt} today={today} />
          ))}
        </ul>
      </section>

      <section aria-label={t('bottlenecks.page.candidates')}>
        <h2 className="mb-3 flex items-center gap-1 text-xl font-semibold text-gray-100">{t('bottlenecks.page.candidates')}<InfoTip label={t('bottlenecks.page.candidates')}><p>{t('bottlenecks.page.candidatesHint')}</p></InfoTip></h2>
        <MutationForm action={runBottleneckDiscovery} showSuccessInline className="mb-3">
          <Button type="submit" variant="outline">{t('bottlenecks.page.searchCandidates')}</Button>
        </MutationForm>
        {discoveries.items.length === 0 && discoveries.total === 0 ? (
          <div className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
            <p className="font-semibold text-gray-100">{t('bottlenecks.page.noCandidates')}</p>
            <p className="mt-1 text-sm text-gray-400">
              {t('bottlenecks.page.noCandidatesHint')}
            </p>
          </div>
        ) : discoveries.items.length === 0 ? (
          <div className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
            <p className="font-semibold text-gray-100">{t('bottlenecks.page.outOfRange')}</p>
            <p className="mt-1 text-sm text-gray-400">
              {t('bottlenecks.page.outOfRangeHint', {
                total: discoveries.total,
                pages: totalPages,
                pagesWord: totalPages === 1 ? t('bottlenecks.page.pageOne') : t('bottlenecks.page.pageMany'),
              })}
            </p>
            <nav aria-label={t('bottlenecks.page.backAria')} className="mt-3 flex flex-wrap gap-2 text-sm">
              <Link
                className="inline-flex min-h-11 items-center rounded-lg px-4 font-medium text-teal-300 hover:bg-gray-800"
                href="/cuellos"
              >
                {t('bottlenecks.page.firstPage')}
              </Link>
              {totalPages > 1 ? (
                <Link
                  className="inline-flex min-h-11 items-center rounded-lg px-4 font-medium text-teal-300 hover:bg-gray-800"
                  href={pageHref(totalPages)}
                >
                  {t('bottlenecks.page.lastPage')}
                </Link>
              ) : null}
            </nav>
          </div>
        ) : (
          <>
            <ul className="grid gap-3 sm:grid-cols-2">
              {discoveries.items.map((item) => (
                <DiscoveryCard item={item} key={item.id} t={t} fmt={fmt} locale={locale} today={today} />
              ))}
            </ul>
            <nav aria-label={t('bottlenecks.page.pagerAria')} className="mt-4 flex items-center gap-2 text-sm">
              {page > 1 ? (
                <Link
                  className="inline-flex min-h-11 items-center rounded-lg px-4 font-medium text-gray-400 hover:bg-gray-800 hover:text-gray-100"
                  href={pageHref(page - 1)}
                >
                  {t('bottlenecks.page.prev')}
                </Link>
              ) : null}
              <span className="px-2 text-gray-500">{t('bottlenecks.page.page', { page })}</span>
              {discoveries.has_more ? (
                <Link
                  className="inline-flex min-h-11 items-center rounded-lg px-4 font-medium text-gray-400 hover:bg-gray-800 hover:text-gray-100"
                  href={pageHref(page + 1)}
                >
                  {t('bottlenecks.page.next')}
                </Link>
              ) : null}
            </nav>
          </>
        )}
      </section>

      <footer className="border-t border-gray-800 pt-3 text-xs text-gray-500">
        <p>{bottleneckText(bottlenecks.method, locale)} · {bottleneckText(bottlenecks.limitation, locale)}</p>
        <p className="mt-1">{bottleneckText(discoveries.note, locale)}</p>
      </footer>
    </main>
  );
}
