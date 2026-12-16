import Link from 'next/link';
import { ArrowUpRight } from 'lucide-react';
import { ExternalNewsHeadline } from '@/components/research/ExternalNewsHeadline';
import { safeHttpUrl } from '@/components/research/ClaimEvidenceList';
import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import { alertCardCopy } from '@/lib/alerts/card-copy';
import { alertSourceLabel } from '@/lib/alerts/source-label';
import { displaySeverity, hasVerifiableHeadline } from '@/lib/alerts/triggered-groups';
import { etiquetaCanal, etiquetaErrorEntrega, etiquetaEstadoEntrega, SIN_REGISTRO_ENTREGA } from '@/lib/alerts/delivery-labels';
import { alertThesisHref } from '@/lib/alerts/card-destination';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';

const normalize = (value: string) => value.replace(/\s+/g, ' ').trim().toLowerCase();

/**
 * Detalle técnico sin repetir lo ya leído: el título del productor suele
 * ser «Noticia sobre X: <titular>» y el mensaje repite el titular/resumen
 * que la tarjeta ya enseña en grande. Esas líneas no aportan y convertían
 * cada tarjeta en un desplegable más; solo queda lo que añade algo.
 */
function technicalBeyondHeadline(technical: string, shown: string[]): string {
    const shownNormalized = shown.map(normalize).filter(Boolean);
    return technical
        .split('\n')
        .map((line) => line.trim())
        .filter((line) => {
            if (!line) return false;
            const normalized = normalize(line);
            return !shownNormalized.some((text) =>
                normalized === text
                // Prefijo del productor + titular ya mostrado («Noticia
                // sobre ASML: <titular>»): el resto es la empresa, que
                // ya encabeza la tarjeta.
                || (normalized.includes(text) && normalized.length - text.length <= 40));
        })
        .join('\n');
}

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
    const headline = publicHeadline || copy.summary;
    const showOriginalSeverity = (declared === 'critical' || declared === 'high') && displaySeverity(item) !== declared;
    // Veracidad: una degradación nunca se pinta sin su porqué. Si falta el
    // titular verificable, la tarjeta lo dice junto al aviso; el grado
    // declarado se conserva en el detalle.
    const showHeadlineNote = showOriginalSeverity && !hasVerifiableHeadline(item);
    const technical = technicalBeyondHeadline(copy.technical, [headline, copy.summary, copy.sourceHeadline ?? '']);
    // Evidencia de entrega por aviso, en el detalle (la fila no repite
    // chips por canal: ruido). Cada canal declarado muestra su estado —
    // «sin registro» cuando el motor no guardó entrega— y el motivo:
    // el conocido traducido; el desconocido, una etiqueta genérica.
    // Los registros heredados pueden llevar salida libre del proveedor o
    // destinos: nunca se pinta el texto crudo.
    const deliveryChannels = [...new Set(item.channels)];
    const deliveryLines = deliveryChannels.map((channel) => {
        const delivery = item.deliveries[channel];
        const statusText = etiquetaEstadoEntrega(delivery?.status ?? SIN_REGISTRO_ENTREGA, t);
        const reason = etiquetaErrorEntrega(delivery?.error, t);
        return { channel, text: `${etiquetaCanal(channel, t)}: ${statusText}${reason ? ` · ${reason}` : ''}` };
    });
    // El detalle siempre tiene algo que leer (la evidencia de entrega), así
    // que el desplegable se pinta siempre.
    const showDetails = true;

    return <>
        {/* El titular es lo que se lee: manda sobre el encabezado de
            empresa/tipo y la fuente va pegada debajo, como firma. */}
        {publicHeadline
            ? <ExternalNewsHeadline headline={publicHeadline} className="mt-1 text-base font-medium leading-snug text-gray-100" />
            : <p className="mt-1 text-base font-medium leading-snug text-gray-100">{copy.summary}</p>}
        {item.anomaly ? (
            <p className="mt-1 text-sm font-medium text-gray-300" data-testid="alert-anomaly">
                {t(item.anomaly.severity === 'extremo' ? 'alerts.triggered.anomalyExtreme' : 'alerts.triggered.anomalyNotable', {
                    pct: new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero' }).format(item.anomaly.todayPct / 100),
                    percentile: new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', { maximumFractionDigits: 0 }).format(item.anomaly.percentileAbs),
                    sessions: item.anomaly.sessions,
                })}
            </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-x-3 text-sm">
            {item.alert_type === 'daily_digest' ? (
                <Link className="inline-flex min-h-11 items-center font-semibold text-teal-300 underline underline-offset-2 hover:text-teal-200"
                    href="/portfolio?tab=movimientos#portfolio-market-moves">
                    {t('alerts.card.dailyDigestViewPortfolio')}
                </Link>
            ) : eventSource ? (
                <a className="inline-flex min-h-11 items-center gap-0.5 font-semibold text-teal-300 underline underline-offset-2 hover:text-teal-200"
                    href={eventSource} rel="noopener noreferrer" target="_blank"
                    aria-label={`${t('alerts.triggered.openEventSource')}${sourceLabel ? ` · ${sourceLabel}` : ''}`}>
                    {sourceLabel ?? t('alerts.triggered.openEventSource')}
                    <ArrowUpRight aria-hidden="true" className="size-3.5 shrink-0" />
                </a>
            ) : sourceLabel ? (
                // Fuente declarada sin enlace: se firma igual, sin inventar
                // URL. Sin fuente declarada no se pinta la frase de ausencia
                // en cada tarjeta: el resumen ya dice si falta titular.
                <span className="text-gray-400">{sourceLabel}</span>
            ) : null}
            {item.groupedCount ? (
                <span className="text-gray-400" data-testid="alert-grouped-copies">
                    {t('alerts.triggered.groupedCopies', { count: item.groupedCount + 1 })}
                </span>
            ) : null}
            {item.ticker ? (
                <Link className="inline-flex min-h-11 items-center text-gray-300 hover:text-teal-200 hover:underline"
                    href={alertThesisHref(item.ticker, item.id)}>
                    {t('alerts.triggered.reviewThesis', { ticker: item.ticker })}
                </Link>
            ) : null}
        </div>
        {showHeadlineNote ? (
            <p className="mt-1 text-sm text-gray-400" data-testid="alert-headline-note">
                {t('alerts.triggered.noVerifiableHeadline', {
                    declared: t(declared === 'critical' ? 'alerts.triggered.groupSeverityCritical' : 'alerts.triggered.groupSeverityHigh'),
                    shown: t(displaySeverity(item) === 'high' ? 'alerts.triggered.groupSeverityHigh' : 'alerts.triggered.groupSeverityMedium'),
                })}
            </p>
        ) : null}
        {showDetails ? (
        <details className="text-sm text-gray-400">
            <summary className="flex min-h-11 cursor-pointer items-center text-gray-300 sm:min-h-10">{t('alerts.triggered.alertDetails')}</summary>
            {showOriginalSeverity ? (
                <p>{t('brain.library.original')}: {t(declared === 'critical' ? 'alerts.triggered.groupSeverityCritical' : 'alerts.triggered.groupSeverityHigh')}</p>
            ) : null}
            {deliveryLines.length > 0
                ? deliveryLines.map((line) => <p key={line.channel} data-testid={`delivery-evidence-${line.channel}`}>{line.text}</p>)
                : <p data-testid="delivery-evidence-none">{t('alerts.triggered.noChannels')}</p>}
            {technical ? <p className="whitespace-pre-wrap break-words">{technical}</p> : null}
        </details>
        ) : null}
    </>;
}
