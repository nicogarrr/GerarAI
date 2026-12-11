import { auditBlockSummary } from '@/lib/research/audit-block-summary';
import { createFormatters } from '@/lib/format';
import { intlLocale, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

export function SourceAuditBlockNotice({ audits, locale }: {
    audits: Parameters<typeof auditBlockSummary>[0];
    locale: Locale;
}) {
    const summary = auditBlockSummary(audits);
    if (!summary) return null;
    const t = createTranslator(locale);
    const fmt = createFormatters(locale);
    const list = new Intl.ListFormat(intlLocale(locale), { style: 'long', type: 'conjunction' });
    return (
        <div role="status" className="rounded-lg border border-amber-700/60 bg-amber-950/20 p-3 text-sm leading-6 text-amber-200">
            <p>{t('research.fichaAuditStatusBlocked', {
                blocked: fmt.formatNumber(summary.blocked, { maximumFractionDigits: 0 }),
                total: fmt.formatNumber(summary.total, { maximumFractionDigits: 0 }),
                date: fmt.formatUserDate(summary.oldest),
                reasons: list.format(summary.reasons.map((reason) => t(reason))),
            })}</p>
            <p>{t('research.fichaAuditStatusNext', { steps: list.format(summary.nextSteps.map((step) => t(step))) })}</p>
        </div>
    );
}
