import Link from 'next/link';
import { ExternalNewsHeadline } from '@/components/research/ExternalNewsHeadline';
import { safeHttpUrl } from '@/components/research/ClaimEvidenceList';
import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import { alertCardCopy } from '@/lib/alerts/card-copy';
import { alertSourceLabel } from '@/lib/alerts/source-label';
import { displaySeverity } from '@/lib/alerts/triggered-groups';
import { alertThesisHref } from '@/lib/alerts/card-destination';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';

export default function TriggeredAlertEvidence({ item, t, locale }: {
    item: TriggeredAlertDelivery;
    t: TranslateFn;
    locale: Locale;
}) {
    const copy = alertCardCopy(item, t, locale);
    const declared = item.originalSeverity ?? item.severity;
    const eventSource = safeHttpUrl(item.sourceUrl);
    const sourceLabel = alertSourceLabel(item);
    const publicHeadline = eventSource ? item.publicSourceHeadline?.trim() : null;
    const showOriginalSeverity = (declared === 'critical' || declared === 'high') && displaySeverity(item) !== declared;
    // Sin titular ni texto propio, el desplegable quedaba como caja oscura
    // vacía: solo se pinta si dentro hay algo que leer.
    const showDetails = showOriginalSeverity || copy.technical.trim() !== '';

    return <>
        {publicHeadline
            ? <ExternalNewsHeadline headline={publicHeadline} className="mt-1 text-sm text-gray-300" />
            : <p className="mt-1 text-sm text-gray-300">{copy.summary}</p>}
        {item.groupedCount ? (
            <p className="mt-1 text-sm text-gray-400" data-testid="alert-grouped-copies">
                {t('alerts.triggered.groupedCopies', { count: item.groupedCount + 1 })}
            </p>
        ) : null}
        {item.anomaly ? (
            <p className="mt-1 text-sm font-medium text-gray-300" data-testid="alert-anomaly">
                {t(item.anomaly.severity === 'extremo' ? 'alerts.triggered.anomalyExtreme' : 'alerts.triggered.anomalyNotable', {
                    pct: new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero' }).format(item.anomaly.todayPct / 100),
                    percentile: new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', { maximumFractionDigits: 0 }).format(item.anomaly.percentileAbs),
                    sessions: item.anomaly.sessions,
                })}
            </p>
        ) : null}
        <div className="mt-1 flex flex-wrap items-center gap-x-4">
            {item.alert_type === 'daily_digest' ? (
                <Link className="inline-flex min-h-11 items-center text-xs font-semibold text-teal-300 underline underline-offset-2 hover:text-teal-200"
                    href="/portfolio?tab=movimientos#portfolio-market-moves">
                    {t('alerts.card.dailyDigestViewPortfolio')}
                </Link>
            ) : eventSource ? (
                <a className="inline-flex min-h-11 items-center text-xs font-semibold text-teal-300 underline underline-offset-2 hover:text-teal-200"
                    href={eventSource} rel="noopener noreferrer" target="_blank">
                    {t('alerts.triggered.openEventSource')}{sourceLabel ? ` · ${sourceLabel}` : ''}
                </a>
            ) : <span className="text-xs text-gray-400">{sourceLabel ?? t('alerts.triggered.eventSourceMissing')}</span>}
            {item.ticker ? (
                <Link className="inline-flex min-h-11 items-center text-xs text-gray-300 hover:text-teal-200 hover:underline"
                    href={alertThesisHref(item.ticker, item.id)}>
                    {t('alerts.triggered.reviewThesis', { ticker: item.ticker })}
                </Link>
            ) : null}
        </div>
        {showDetails ? (
        <details className="mt-1 text-xs text-gray-400">
            <summary className="min-h-11 cursor-pointer py-2 text-gray-300 sm:min-h-10">{t('alerts.triggered.alertDetails')}</summary>
            {showOriginalSeverity ? (
                <p>{t('brain.library.original')}: {t(declared === 'critical' ? 'alerts.triggered.groupSeverityCritical' : 'alerts.triggered.groupSeverityHigh')}</p>
            ) : null}
            {copy.technical.trim() ? <p className="whitespace-pre-wrap break-words">{copy.technical}</p> : null}
        </details>
        ) : null}
    </>;
}
