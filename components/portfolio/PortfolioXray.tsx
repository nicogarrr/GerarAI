import Link from 'next/link';
import { createTranslator } from '@/lib/i18n/translate';
import { createFormatters } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslationKey } from '@/lib/i18n/t';
import { etiquetaSector } from '@/lib/labels';
import { InfoTip } from '@/components/ui/info-tip';
import { xrayFindings, type PortfolioXray as PortfolioXrayData, type PortfolioXrayRule } from '@/lib/portfolio/xray-display';

const LINE_KEYS: Record<string, TranslationKey> = {
    posicion_unica: 'portfolio.xray.posicion_unica',
    divisa_unica: 'portfolio.xray.divisa_unica',
    sector_unico: 'portfolio.xray.sector_unico',
    pais_unico: 'portfolio.xray.pais_unico',
    cuenta_unica: 'portfolio.xray.cuenta_unica',
    precio_obsoleto: 'portfolio.xray.precio_obsoleto',
    efectivo_ocioso: 'portfolio.xray.efectivo_ocioso',
    solapamiento_indirecto: 'portfolio.xray.solapamiento_indirecto',
};

/**
 * Radiografía de la cartera: una línea por hallazgo (severidad, valor,
 * umbral y explicación), detalle tras la (i). La misma evaluación del
 * backend alimenta Cartera y Alertas; sin hallazgos no se pinta nada.
 */
export default function PortfolioXray({ xray, locale, variant = 'portfolio' }: {
    xray: PortfolioXrayData | null;
    locale: Locale;
    variant?: 'portfolio' | 'alerts';
}) {
    const ti = createTranslator(locale);
    const f = createFormatters(locale);
    const findings = xrayFindings(xray);
    if (findings.length === 0) return null;

    const formatValue = (rule: PortfolioXrayRule, value: number) =>
        rule.unit === 'days'
            ? f.formatNumber(value, { maximumFractionDigits: 0 })
            : f.formatPercent(value, { fromRatio: true, digits: 1 });
    const subject = (rule: PortfolioXrayRule) =>
        rule.id === 'sector_unico' && rule.subject
            ? etiquetaSector(rule.subject, f.locale)
            : (rule.subject ?? '');

    return (
        <section
            aria-label={ti(variant === 'alerts' ? 'portfolio.xray.alertsTitle' : 'portfolio.xray.title')}
            data-testid="portfolio-xray"
            className="mb-4 rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-3"
        >
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h2 className="text-sm font-semibold text-gray-100">
                    {ti(variant === 'alerts' ? 'portfolio.xray.alertsTitle' : 'portfolio.xray.title')}
                </h2>
                {variant === 'alerts' ? (
                    <Link prefetch={false} href="/portfolio" className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200">
                        {ti('portfolio.xray.openPortfolio')}
                    </Link>
                ) : null}
            </div>
            <ul className="mt-1 space-y-0.5">
                {findings.map((rule) => {
                    const key = LINE_KEYS[rule.id];
                    if (!key || rule.value == null) return null;
                    const high = rule.severity === 'high';
                    const value = formatValue(rule, rule.value);
                    const threshold = formatValue(rule, rule.threshold);
                    return (
                        <li key={rule.id} className="flex items-center gap-2 text-sm text-gray-300">
                            <span aria-hidden="true" className={`size-2 shrink-0 rounded-full ${high ? 'bg-red-400' : 'bg-teal-300'}`} />
                            <span className="min-w-0">
                                <span className={high ? 'font-medium text-red-300' : 'font-medium text-teal-200'}>
                                    {ti(high ? 'portfolio.xray.severityHigh' : 'portfolio.xray.severityMedium')}
                                </span>
                                {' · '}
                                {ti(key, { subject: subject(rule), value, threshold })}
                            </span>
                            <InfoTip label={ti('portfolio.xray.title')}>
                                <p>{ti('portfolio.xray.detail', {
                                    severity: ti(high ? 'portfolio.xray.severityHigh' : 'portfolio.xray.severityMedium'),
                                    value,
                                    threshold,
                                })}</p>
                                {(rule.subjects?.length ?? 0) > 1 ? (
                                    <p>{ti('portfolio.xray.detailSubjects', { subjects: rule.subjects!.join(', ') })}</p>
                                ) : null}
                                <p>{ti('portfolio.xray.detailMethod')}</p>
                            </InfoTip>
                        </li>
                    );
                })}
            </ul>
        </section>
    );
}
