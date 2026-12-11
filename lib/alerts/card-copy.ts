import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';

export type AlertCardCopy = {
    heading: string;
    summary: string;
    technical: string;
    sourceHeadline: string | null;
    /** Sufijo de fecha realmente usado en el heading (con su « · »), para que
     *  quien renderiza pueda quitarlo cuando repite la fecha de entrega. */
    dateSuffix: string | null;
};

function eventDateLabel(alert: TriggeredAlertDelivery, locale: Locale): string | null {
    // The event date is only shown when the API has a source-backed date.
    // GDELT's first-seen is labeled instead of passing as publication.
    const parsedDate = alert.eventDate ? new Date(alert.eventDate) : null;
    const eventDate = parsedDate && !Number.isNaN(parsedDate.getTime())
        ? new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Europe/Madrid' }).format(parsedDate)
        : null;
    return eventDate && eventDate !== 'N/D' ? eventDate : null;
}

/** No prose is inferred from a model score or an external headline. */
export function alertCardCopy(alert: TriggeredAlertDelivery, t: TranslateFn, locale: Locale): AlertCardCopy {
    const company = alert.companyName?.trim() || alert.ticker || null;
    const form = sourceForm(alert);
    const kind = form ?? (alert.alert_type === 'tracked_news' ? t('alerts.card.kindNews') : alert.alert_type === 'news_material_update' ? t('alerts.card.kindMaterialNews') : t('alerts.card.kindAlert'));
    const date = eventDateLabel(alert, locale);
    const dateSuffix = date ? ` · ${alert.eventDateSource === 'gdelt_first_seen' ? t('alerts.card.dateDetected', { date }) : date}` : null;
    const suffix = dateSuffix ?? '';
    const headline = alertSourceHeadline(alert);
    if (!company) {
        // Portfolio-level alerts (daily digest) and unlinked ones have no company:
        // never print a placeholder company, show the alert's own title.
        const title = alert.title?.trim() || kind;
        return {
            heading: `${headline ? kind : title}${suffix}`,
            summary: headline ?? (alert.alert_type === 'daily_digest'
                ? t('alerts.card.summaryDailyDigest')
                : alert.alert_type === 'macro_event'
                    ? t('alerts.card.summaryMacroEvent')
                    : t('alerts.card.summaryUnlinked')),
            sourceHeadline: headline,
            technical: `${alert.title}\n${alert.message}`,
            dateSuffix,
        };
    }
    const summary = form
        ? t('alerts.card.formSummary', { form, company })
        : headline ?? (alert.alert_type === 'tracked_news'
            ? t('alerts.card.trackedNewsFallback', { company })
            : alert.alert_type.includes('news')
                ? t('alerts.card.newsNoHeadline', { company })
                : alertOwnText(alert, company, t));
    return { heading: `${company} · ${kind}${suffix}`, summary, sourceHeadline: headline, technical: `${alert.title}\n${alert.message}`, dateSuffix };
}

const sourceForm = (alert: Pick<TriggeredAlertDelivery, 'eventForm'>) =>
    /^(?:10-K|10-Q|8-K|20-F|6-K)$/.test(alert.eventForm ?? '') ? alert.eventForm : null;

/** Use the source field first; legacy tracked-news titles use the ES/EN producer prefixes. */
export function alertSourceHeadline(alert: Pick<TriggeredAlertDelivery, 'alert_type' | 'title' | 'eventHeadline' | 'eventForm'>): string | null {
    if (!alert.alert_type.includes('news') || sourceForm(alert)) return null;
    const explicit = alert.eventHeadline?.trim();
    if (explicit) return explicit;
    if (alert.alert_type !== 'tracked_news') return null;
    return /^(?:Noticia sobre|News about) [^:]+:\s*(.+)$/i.exec(alert.title.trim())?.[1].trim() || null;
}

/**
 * El resumen de la tarjeta ES el titular de la fuente (no relleno): true
 * cuando alertSourceHeadline devuelve un titular, false en caso contrario.
 * Es el chequeo booleano que el guard scripts/alerts-card-copy-guard.test.ts
 * usa para proteger la honestidad de las tarjetas de alerta. La equivalencia
 * es exacta: en alertCardCopy el resumen es el titular siempre que existe
 * (con empresa o sin ella) y el texto honesto sin titular en caso contrario;
 * con formulario SEC el resumen es el del formulario y aquí no hay titular.
 */
export function alertSummaryIsSourceHeadline(alert: Pick<TriggeredAlertDelivery, 'alert_type' | 'title' | 'eventHeadline' | 'eventForm'>): boolean {
    return alertSourceHeadline(alert) !== null;
}

/** A news alert without either a source link or a source headline is not shown. */
export function alertCardIsPublishable(alert: Pick<TriggeredAlertDelivery, 'alert_type' | 'title' | 'eventHeadline' | 'eventForm' | 'sourceUrl'>): boolean {
    return !alert.alert_type.includes('news') || Boolean(alert.sourceUrl?.trim() || alertSourceHeadline(alert));
}

/** Texto propio de la alerta (regla, posiciones cortas, cribado) en vez de una frase genérica. */
function alertOwnText(alert: TriggeredAlertDelivery, company: string, t: TranslateFn): string {
    const message = (alert.message ?? '').replace(/\s+/g, ' ').trim();
    if (/rule matched: observed=/i.test(message)) {
        return t('alerts.card.ruleMatched', { title: alert.title.trim(), company });
    }
  if (message && message.length <= 280 && !/^[\w.-]+: [A-Z][a-z]+ .*\b(found|classified|requires)\b/.test(message)) {
    return message;
  }
  return t('alerts.card.fallback', { company, title: alert.title.trim() || t('alerts.card.fallbackNoDetail') });
}
