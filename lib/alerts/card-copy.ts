import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
// @ts-expect-error TS5097: explicit extension for the Node strip-types guards.
import { isDailyDigestSessionGap } from './daily-digest.ts';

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
    const form = alertSourceForm(alert);
    const kind = form ?? (alert.alert_type === 'tracked_news' ? t('alerts.card.kindNews') : alert.alert_type === 'news_material_update' ? t('alerts.card.kindMaterialNews') : t('alerts.card.kindAlert'));
    const date = eventDateLabel(alert, locale);
    const dateSuffix = date ? ` · ${alert.eventDateSource === 'gdelt_first_seen' ? t('alerts.card.dateDetected', { date }) : date}` : null;
    const suffix = dateSuffix ?? '';
    if (alert.alert_type === 'thesis_watch' && alert.watchReading) {
        const { status, label } = alert.watchReading;
        const notice = status === 'unverified'
            ? t('researchShared.watchReading.unverified') : t('researchShared.watchReading.unchanged');
        return {
            heading: company ? `${company} · ${kind}${suffix}` : `${kind}${suffix}`,
            summary: label ? `${notice} · ${label}` : notice,
            technical: alert.message,
            sourceHeadline: null,
            dateSuffix,
        };
    }
    const headline = alertSourceHeadline(alert);
    if (!company) {
        // Portfolio-level alerts (daily digest) and unlinked ones have no company:
        // never print a placeholder company, show the alert's own title.
        const title = alert.title?.trim() || kind;
        return {
            heading: `${headline ? kind : title}${suffix}`,
            summary: headline ?? (alert.alert_type === 'daily_digest'
                ? dailyDigestSummary(alert, t, locale) ?? t('alerts.card.summaryDailyDigest')
                : alert.alert_type === 'session_briefing'
                    ? t('alerts.card.summarySessionBriefing')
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
            : alert.alert_type.includes('news') || alert.alert_type === 'thesis_invalidation'
                ? t('alerts.card.newsNoHeadline', { company })
                : alertOwnText(alert, company, t, locale));
    return { heading: `${company} · ${kind}${suffix}`, summary, sourceHeadline: headline, technical: `${alert.title}\n${alert.message}`, dateSuffix };
}

export const alertSourceForm = (alert: { eventForm?: string | null }) =>
    /^(?:10-K|10-Q|8-K|20-F|6-K)$/.test(alert.eventForm ?? '') ? alert.eventForm ?? null : null;

type HeadlineFields = Pick<TriggeredAlertDelivery, 'alert_type' | 'eventHeadline' | 'publicSourceHeadline'>
    & Partial<Pick<TriggeredAlertDelivery, 'title' | 'eventForm'>>;

/** Use the source field first; legacy tracked-news titles use the ES/EN producer prefixes. */
export function alertSourceHeadline(alert: HeadlineFields): string | null {
    // thesis_invalidation nace de la misma noticia: su titular de origen
    // es el resumen, no un genérico «sin titular» (el servidor ya lo
    // expone en eventHeadline para esta familia).
    if ((!alert.alert_type.includes('news') && alert.alert_type !== 'thesis_invalidation')
        || alertSourceForm(alert)) return null;
    const explicit = alert.eventHeadline?.trim();
    if (explicit) return explicit;
    // El titular público verificado por el backend es el mismo titular de
    // la fuente: Inicio lo ignoraba y enseñaba «sin titular» (o solo la
    // severidad) en críticas que sí lo traían (auditoría 2026-12-14).
    const publicHeadline = alert.publicSourceHeadline?.trim();
    if (publicHeadline) return publicHeadline;
    if (alert.alert_type !== 'tracked_news') return null;
    return /^(?:Noticia sobre|News about) [^:]+:\s*(.+)$/i.exec(alert.title?.trim() ?? '')?.[1].trim() || null;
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
export function alertSummaryIsSourceHeadline(alert: Pick<TriggeredAlertDelivery, 'alert_type' | 'title' | 'eventHeadline' | 'publicSourceHeadline' | 'eventForm'>): boolean {
    return alertSourceHeadline(alert) !== null;
}

/** A news alert without either a source link or a source headline is not shown. */
export function alertCardIsPublishable(alert: Pick<TriggeredAlertDelivery, 'alert_type' | 'title' | 'eventHeadline' | 'publicSourceHeadline' | 'eventForm' | 'sourceUrl'>): boolean {
    return (!alert.alert_type.includes('news') && alert.alert_type !== 'thesis_invalidation')
        || Boolean(alert.sourceUrl?.trim() || alertSourceHeadline(alert));
}

/** Plantilla del productor en inglés («Review needed…», «New news for
 *  rule…»): en la interfaz en español no se pinta tal cual, se cae a la
 *  frase llana en español. El titular de la fuente sí se muestra como
 *  viene (es la cita, con su enlace), pero el texto de la casa nunca
 *  queda sin traducir. */
const ENGLISH_TEMPLATE = /^(?:review needed|review required|material news|news about|new news|claim classified|price (?:above|below|change)|earnings (?:in|on|reminder)|rule matched|thesis (?:invalidation|update)|daily digest|session briefing)\b/i;

export function looksEnglishTemplate(text: string): boolean {
    return ENGLISH_TEMPLATE.test(text.trim())
        || /\b(?:requires? (?:thesis )?review|no structural thesis|sufficient confidence|observed value|for rule)\b/i.test(text);
}

/** Texto propio de la alerta (regla, posiciones cortas, cribado) en vez de una frase genérica. */
function alertOwnText(alert: TriggeredAlertDelivery, company: string, t: TranslateFn, locale: Locale): string {
    const message = (alert.message ?? '').replace(/\s+/g, ' ').trim();
    if (/rule matched: observed=/i.test(message)) {
        return t('alerts.card.ruleMatched', { title: alert.title.trim(), company });
    }
  const english = locale === 'es' && looksEnglishTemplate(message);
  if (message && !english && message.length <= 280 && !/^[\w.-]+: [A-Z][a-z]+ .*\b(found|classified|requires)\b/.test(message)) {
    return message;
  }
  const title = alert.title.trim();
  const plainTitle = locale === 'es' && looksEnglishTemplate(title)
    ? t('alerts.card.fallbackNoDetail')
    : title || t('alerts.card.fallbackNoDetail');
  return t('alerts.card.fallback', { company, title: plainTitle });
}

/**
 * Resumen diario con los datos reales del productor (digest_items), en el
 * idioma de la UI: mayores movimientos por |variación|, cuántos valores se
 * movieron de cuántos, y lo no cubierto nombrado (sin datos / hueco de
 * sesión), nunca como 0. Sin digest_items (fila antigua) devuelve null y la
 * tarjeta cae a la frase genérica honesta. Varias posiciones del mismo
 * valor cuentan una vez: la variación es del valor, no de la posición.
 */
export function dailyDigestSummary(
    alert: Pick<TriggeredAlertDelivery, 'digest'>,
    t: TranslateFn,
    locale: Locale,
): string | null {
    const digest = alert.digest;
    if (!digest || !Array.isArray(digest.items)) return null;
    const byTicker = new Map<string, { ticker: string; pct: number | null; status: string | null }>();
    for (const item of digest.items) {
        if (!item || typeof item.ticker !== 'string' || item.ticker.trim() === '') continue;
        const ticker = item.ticker.trim().toUpperCase();
        if (!byTicker.has(ticker)) {
            byTicker.set(ticker, {
                ticker,
                pct: typeof item.pct === 'number' && Number.isFinite(item.pct) ? item.pct : null,
                status: typeof item.status === 'string' ? item.status : null,
            });
        }
    }
    const items = [...byTicker.values()];
    if (items.length === 0) {
        // digest_items presente y vacío: el productor no tenía posiciones que resumir.
        return digest.items.length === 0 ? t('alerts.card.dailyDigestNoPositions') : null;
    }
    const covered = items.filter((item) => item.status === 'disponible' && item.pct !== null);
    const movers = covered
        .filter((item) => item.pct !== 0)
        .sort((a, b) => Math.abs(b.pct ?? 0) - Math.abs(a.pct ?? 0));
    const gaps = items.filter((item) => isDailyDigestSessionGap(item.status));
    const noData = items.filter((item) => !(item.status === 'disponible' && item.pct !== null) && !isDailyDigestSessionGap(item.status));
    const pctFormat = new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
        style: 'percent', signDisplay: 'always', minimumFractionDigits: 2, maximumFractionDigits: 2,
    });
    const tickerList = (rows: { ticker: string }[]) => {
        const shown = rows.slice(0, 3).map((row) => row.ticker).join(', ');
        return rows.length > 3 ? `${shown} ${t('alerts.card.dailyDigestMore', { n: rows.length - 3 })}` : shown;
    };
    let head: string;
    if (movers.length > 0) {
        head = t('alerts.card.dailyDigestMovers', {
            movers: movers.slice(0, 3).map((item) => `${item.ticker} ${pctFormat.format((item.pct ?? 0) / 100)}`).join(' · '),
            moved: movers.length,
            total: items.length,
        });
    } else if (covered.length > 0) {
        // Cero exacto del productor en todo lo cubierto: sin variación, sin
        // afirmar nada de lo no cubierto (eso va nombrado abajo).
        head = t('alerts.card.dailyDigestNoChange', { covered: covered.length, total: items.length });
    } else {
        head = t('alerts.card.dailyDigestNoData', { total: items.length });
    }
    const parts = [head];
    if (noData.length > 0 && covered.length > 0) {
        parts.push(t('alerts.card.dailyDigestNoDataList', { tickers: tickerList(noData) }));
    }
    if (gaps.length > 0) {
        parts.push(t('alerts.card.dailyDigestGapList', { tickers: tickerList(gaps) }));
    }
    if (digest.coverage === 'parcial' || digest.coverage === 'partial') {
        parts.push(t('alerts.card.dailyDigestPartial'));
    }
    return `${parts.join('; ')}.`;
}
