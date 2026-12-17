import { getDataSourcesHealth } from '@/lib/actions/data-sources.actions';
import { getFormat, getT } from '@/lib/i18n/server';
import type { TranslateFn } from '@/lib/i18n/translate';
import { withSettingsTimeout } from '@/lib/settings/with-timeout';
import { parseDataSourcesHealth, type DataSourcesHealth } from '@/lib/system/data-sources-health';
import SectionRetry from '@/components/settings/SectionRetry';

/**
 * Panel compacto de salud de fuentes/proveedores (P11), en Conexiones.
 * Resumen por estado y solo los nombres que importan: las que fallan o
 * están degradadas, los frenos por límite y, plegadas, las sin comprobar.
 * Las sanas se cuentan, no se listan (serían ~45 filas de ruido).
 */
export function DataSourcesHealthView({ health, t, formatDate }: {
    health: DataSourcesHealth;
    t: TranslateFn;
    formatDate: (iso: string) => string;
}) {
    const { counts } = health;
    return (
        <div data-testid="data-sources-health">
            <p className="text-base text-ink-emphasis">
                {/* Sin comprobar no es verde: el titular lo nombra y va en
                    ámbar, igual que con problemas. Solo «Todo en orden»
                    cuando todas constan sanas (ver data-sources-health). */}
                <span className={health.overall === 'healthy' ? undefined : 'font-medium text-amber-300 appearance-light:text-overlay-warning-ink'}>
                    {health.overall === 'healthy'
                        ? t('settings.sourcesHealth.overallHealthy')
                        : health.overall === 'degraded'
                            ? t('settings.sourcesHealth.overallDegraded')
                            : t('settings.sourcesHealth.overallUnknown', { unchecked: counts.unknown })}
                </span>
                {' · '}
                {t('settings.sourcesHealth.summary', {
                    healthy: counts.healthy,
                    problems: counts.failing + counts.degraded,
                    unchecked: counts.unknown,
                })}
            </p>
            {health.problems.length > 0 ? (
                <ul className="mt-3 space-y-1.5 text-base">
                    {health.problems.map((source) => (
                        <li key={source.name} className={source.status === 'failing' ? 'text-feedback-error-ink' : 'text-chrome-ink'}>
                            {source.name}: {source.status === 'failing'
                                ? t('settings.sourcesHealth.failing', { failures: source.consecutiveFailures })
                                : t('settings.sourcesHealth.degraded')}
                            {source.lastCheckedAt
                                ? ` · ${t('settings.sourcesHealth.lastChecked', { date: formatDate(source.lastCheckedAt) })}`
                                : ''}
                        </li>
                    ))}
                </ul>
            ) : null}
            {health.brakes.length > 0 ? (
                <ul className="mt-3 space-y-1.5 text-base text-chrome-ink">
                    {health.brakes.map((brake) => (
                        <li key={brake.provider}>
                            {brake.minutesLeft === null
                                ? t('settings.sourcesHealth.brake', { provider: brake.provider })
                                : t('settings.sourcesHealth.brakeMinutes', { provider: brake.provider, minutes: brake.minutesLeft })}
                        </li>
                    ))}
                </ul>
            ) : null}
            {health.unchecked.length > 0 ? (
                <details className="mt-3 text-base text-ink-secondary">
                    <summary className="flex min-h-11 cursor-pointer items-center py-2 text-base text-ink-emphasis">
                        {t('settings.sourcesHealth.uncheckedTitle', { count: health.unchecked.length })}
                    </summary>
                    <p className="leading-6">{health.unchecked.map((s) => s.name).join(' · ')}</p>
                    <p className="mt-1 leading-6">{t('settings.sourcesHealth.uncheckedNote')}</p>
                </details>
            ) : null}
        </div>
    );
}

export default async function DataSourcesHealthPanel() {
    const [t, fmt] = await Promise.all([getT(), getFormat()]);
    const health = parseDataSourcesHealth(
        await withSettingsTimeout(getDataSourcesHealth().catch(() => null)),
    );
    if (!health) return <SectionRetry />;
    return (
        <DataSourcesHealthView
            health={health}
            t={t}
            formatDate={(iso) => fmt.formatUserDateTime(iso, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}
        />
    );
}
