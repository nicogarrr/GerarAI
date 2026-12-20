import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import { displaySeverity, portfolioWeight, triggeredFamily } from './triggered-groups';

/**
 * «Por qué importa» de una alerta, derivado solo de sus datos reales:
 * severidad pintada, peso en tus posiciones (o fuera de cartera, o
 * aviso general), dirección del hecho cuando consta, familia del
 * aviso, anomalía de precio si se puntuó y si trae fuente enlazada.
 * Nada se infiere del titular ni de un modelo.
 *
 * Existe porque el panel «Ver análisis» salía vacío para casi todo:
 * el análisis estructurado del servidor solo se encola para
 * tracked_news con evento, titular y URL verificables
 * (alert_analysis_service.queue_analysis), pero el botón se pinta en
 * todas las tarjetas. Este bloque se calcula en el cliente con lo
 * que la propia alerta ya declara, así el panel nunca abre mudo y
 * el análisis del servidor, cuando existe, se suma debajo.
 */
export function alertWhyItMatters(
    alert: TriggeredAlertDelivery,
    t: TranslateFn,
    locale: Locale,
): string[] {
    const lines: string[] = [];
    const company = alert.companyName?.trim() || alert.ticker || null;
    const weight = portfolioWeight(alert);
    const severity = displaySeverity(alert);
    const severityLabel = t(
        severity === 'critical' ? 'alerts.triggered.groupSeverityCritical'
            : severity === 'high' ? 'alerts.triggered.groupSeverityHigh'
                : severity === 'low' || severity === 'info' ? 'alerts.triggered.groupSeverityLow'
                    : 'alerts.triggered.groupSeverityMedium',
    );
    const weightLabel = new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
        maximumFractionDigits: 1,
    }).format(weight);

    if (weight > 0 && company) {
        lines.push(t('alerts.triggered.whyInPortfolio', {
            severity: severityLabel, company, weight: weightLabel,
        }));
    } else if (company) {
        lines.push(t('alerts.triggered.whyOutsidePortfolio', {
            severity: severityLabel, company,
        }));
    } else {
        lines.push(t('alerts.triggered.whyGeneral', { severity: severityLabel }));
    }

    const direction = (alert.impactDirection ?? '').trim().toLowerCase();
    if (['negative', 'negativo', 'negativa', 'bearish', 'adverse', 'adverso', 'adversa'].includes(direction)) {
        lines.push(t('alerts.triggered.whyDirectionNegative'));
    } else if (['positive', 'positivo', 'positiva', 'bullish', 'favorable', 'alcista'].includes(direction)) {
        lines.push(t('alerts.triggered.whyDirectionPositive'));
    } else if (['mixed', 'mixto', 'mixta'].includes(direction)) {
        lines.push(t('alerts.triggered.whyDirectionMixed'));
    }

    const kind = alert.alert_type.toLowerCase();
    if (kind === 'thesis_invalidation' || kind === 'news_potential_invalidation') {
        lines.push(t('alerts.triggered.whyThesis'));
    } else if (kind === 'daily_digest' || kind === 'session_briefing') {
        lines.push(t('alerts.triggered.whyDigest'));
    } else {
        const family = triggeredFamily(alert.alert_type);
        lines.push(t(
            family === 'price' ? 'alerts.triggered.whyPrice'
                : family === 'filing' ? 'alerts.triggered.whyFiling'
                    : family === 'insider' ? 'alerts.triggered.whyInsider'
                        : family === 'news' ? 'alerts.triggered.whyNews'
                            : 'alerts.triggered.whyGeneric',
        ));
    }

    if (alert.anomaly) {
        const pct = new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
            style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1,
            signDisplay: 'exceptZero',
        }).format(alert.anomaly.todayPct / 100);
        lines.push(t('alerts.triggered.whyAnomaly', { pct }));
    }

    if (alert.sourceUrl && /^https?:\/\//i.test(alert.sourceUrl)) {
        lines.push(alert.sourceName?.trim()
            ? t('alerts.triggered.whyWithSource', { source: alert.sourceName.trim() })
            : t('alerts.triggered.whyWithSourceLink'));
    } else if (triggeredFamily(alert.alert_type) === 'news') {
        lines.push(t('alerts.triggered.whyNoSource'));
    }

    return lines;
}
