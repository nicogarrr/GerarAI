import type { TranslateFn } from '@/lib/i18n/translate';

/** Annual report labels only. Never infer the rule from an amount or a ticker. */
export function washSaleRuleText(rule: unknown, pending: unknown, t: TranslateFn): string {
    if (rule === 'es-irpf-2m') return t('taxes.values.washRuleEsIrpf2m');
    if (rule === 'es-irpf-1y') return t('taxes.values.washRuleEsIrpf1y');
    if (rule === 'es-irpf-by-listing') return t('taxes.values.washRuleEsIrpfByListing');
    return Array.isArray(pending) && pending.length > 0
        ? t('taxes.values.washRulePending')
        : t('common.na');
}
