import { getFormat, getT } from '@/lib/i18n/server';
import { strategyVerdictKey, type AuditCheck, type StrategyAudit } from '@/lib/research/strategy-audit';

const ORDER = { falla: 0, nd: 1, pasa: 2 } as const;

/** Fallos primero, luego N/D, luego lo que pasa; no se esconde nada. */
export function sortChecks(checks: AuditCheck[]): AuditCheck[] {
    return [...checks].sort((a, b) => ORDER[a.state] - ORDER[b.state]);
}

/** Tarjeta de una estrategia auditada. Sólo tramo de exploración: el holdout no se muestra. */
export async function StrategyAuditCard({ audit }: { audit: StrategyAudit }) {
    const [t, f] = await Promise.all([getT(), getFormat()]);
    const nd = t('propicks.audit.nd');
    const num = (v: number | null) => (v === null ? nd : f.formatNumber(v, { maximumFractionDigits: 2 }));
    const pct = (v: number | null) => (v === null ? nd : f.formatPercent(v));
    const p = audit.prereg;
    const stateLabel = (s: AuditCheck['state']) =>
        s === 'pasa' ? t('propicks.audit.state.pasa') : s === 'falla' ? t('propicks.audit.state.falla') : t('propicks.audit.state.nd');
    return (
        <article className="rounded-xl border border-zinc-800 p-4 sm:p-5" data-testid="strategy-audit-card">
            <h2 className="text-lg font-semibold wrap-anywhere">{audit.key}</h2>
            <p className="mt-1 text-base font-medium text-zinc-200">
                {t('propicks.audit.verdict', { verdict: t(strategyVerdictKey(audit.verdict)) })} · {t('propicks.audit.asOf', { date: audit.asOf ? f.formatMarketDate(audit.asOf) : nd })}
            </p>
            <section className="mt-4 text-sm leading-6" data-testid="audit-prereg">
                <h3 className="font-medium">{t('propicks.audit.prereg')}</h3>
                {p && p.registered ? (
                    <p>
                        {t('propicks.audit.preregOk', {
                            date: p.registeredAt ?? nd,
                            sha: p.sha ? p.sha.slice(0, 10) : nd,
                            until: p.dataUntil ?? nd,
                        })}
                        {p.newData === null ? ` ${t('propicks.audit.newDataNd')}` : p.newData ? ` ${t('propicks.audit.newDataYes')}` : ` ${t('propicks.audit.newDataNo')}`}
                    </p>
                ) : (
                    <p className="text-gray-400" data-testid="audit-exploratory">{t('propicks.audit.exploratory')}</p>
                )}
            </section>
            <section className="mt-4 text-sm leading-6">
                <h3 className="font-medium">{t('propicks.audit.exploration')}</h3>
                <ul className="mt-1 space-y-1">
                    <li>{t('propicks.audit.variants', { n: audit.variants === null ? nd : f.formatNumber(audit.variants) })}</li>
                    <li>{t('propicks.audit.sharpe', { v: num(audit.metrics.sharpe) })}</li>
                    <li>{t('propicks.audit.annualReturn', { v: pct(audit.metrics.annualReturn) })}</li>
                    <li>{t('propicks.audit.dsr', { v: audit.dsr === null ? nd : f.formatNumber(audit.dsr, { maximumFractionDigits: 4 }) })}</li>
                    <li>{t('propicks.audit.maxDd', { v: pct(audit.drawdown?.max ?? audit.metrics.maxDrawdown) })}</li>
                    <li>{t('propicks.audit.consistency', { v: pct(audit.metrics.positiveMonths), worst: pct(audit.metrics.worstMonth) })}</li>
                    {audit.drawdown ? (
                        <li>{t('propicks.audit.ddDuration', { v: audit.drawdown.maxDuration === null ? nd : f.formatNumber(audit.drawdown.maxDuration) })}</li>
                    ) : null}
                    {audit.market ? (
                        <li>{t('propicks.audit.market', { name: audit.market.name, v: num(audit.market.sharpe) })}</li>
                    ) : null}
                    {audit.segmentStability && audit.segmentStability.segments > 0 ? (
                        <li>{t('propicks.audit.segmentStability', { pct: pct(audit.segmentStability.positiveFraction), segments: f.formatNumber(audit.segmentStability.segments), worst: num(audit.segmentStability.worstSharpe) })}</li>
                    ) : null}
                    {audit.delay ? (
                        <li>{t('propicks.audit.delay', { base: num(audit.delay.baseSharpe), delayed: num(audit.delay.delaySharpe) })}</li>
                    ) : null}
                </ul>
            </section>
            <section className="mt-4 text-sm leading-6" data-testid="audit-checks">
                <h3 className="font-medium">{t('propicks.audit.checks')}</h3>
                <ul className="mt-1 space-y-1.5">
                    {sortChecks(audit.checks).map((c) => (
                        <li
                            className={c.state === 'falla' ? 'text-red-400' : c.state === 'nd' ? 'text-zinc-400' : ''}
                            data-state={c.state}
                            key={c.id}
                        >
                            {stateLabel(c.state)}: {c.name}. {c.reason}
                        </li>
                    ))}
                </ul>
            </section>
            {audit.warnings.length > 0 ? (
                <ul className="mt-3 space-y-1 text-sm text-gray-300">
                    {audit.warnings.map((w) => (
                        <li key={w}>{w}</li>
                    ))}
                </ul>
            ) : null}
            <p className="mt-3 text-sm text-gray-400">{t('propicks.audit.notAdvice')}</p>
        </article>
    );
}
