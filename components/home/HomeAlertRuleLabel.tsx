import { formatAlertThreshold } from '@/lib/format';
import type { HomeAlertRule } from '@/lib/home/read-section';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';

/** A threshold that fits is one inline box; oversized decimals can wrap inside it. */
export default function HomeAlertRuleLabel({ alert, tr, locale }: { alert: HomeAlertRule; tr: TranslateFn; locale: Locale }) {
    const labels = {
        price_above: tr('alerts.types.priceAbove'),
        price_below: tr('alerts.types.priceBelow'),
        price_change: tr('alerts.types.priceChange'),
        news: tr('alerts.types.news'),
        earnings: tr('alerts.types.earnings'),
    };
    const prefix = alert.symbol ? `${alert.symbol}: ` : '';
    if (alert.type === 'thesis_invalidation') {
        const name = alert.name?.trim();
        return name ? (name.startsWith(prefix) ? name : prefix + name) : prefix + tr('alerts.view.filterThesis');
    }
    if (!Object.hasOwn(labels, alert.type)) {
        const name = alert.name?.trim();
        return name ? (name.startsWith(prefix) ? name : prefix + name) : alert.symbol || tr('home.alerts.title');
    }
    const label = labels[alert.type as keyof typeof labels];
    if (alert.type === 'news' || alert.type === 'earnings') return `${prefix}${label}`;
    const value = formatAlertThreshold(alert.condition.value, locale);
    const { operator } = alert.condition;
    const supported = typeof operator === 'string' && ['>', '<', '>=', '<=', '==', '!='].includes(operator);
    const metric = alert.type === 'price_change' ? labels.price_change : tr('common.labels.price');
    if (!value || !supported) return `${prefix}${label}`;
    return <>{`${prefix}${metric} ${operator} `}<span className="inline-block max-w-full wrap-anywhere align-baseline tabular-nums" data-testid="alert-rule-threshold">{value}</span></>;
}
