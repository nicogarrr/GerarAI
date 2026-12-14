import type { Metadata } from 'next';
import Link from 'next/link';
import { getStrategyVerdicts } from '@/lib/actions/strategy-lab.actions';
import { StrategyAuditCard } from '@/components/strategyLab/StrategyAuditCard';
import { FinancialGoalsPanel } from '@/components/research/FinancialGoalsPanel';
import { parseStrategyAudits, parseStrategyPanel } from '@/lib/research/strategy-audit';
import { getFormat, getT } from '@/lib/i18n/server';
import { InfoTip } from '@/components/ui/info-tip';
import { DegradedState } from '@/components/ui/degraded-state';
import { HubChildren } from '@/components/layout/HubChildren';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return { title: t('propicks.audit.title'), description: t('propicks.audit.intro') };
}

export default async function EstrategiasPage() {
    const t = await getT();
    let audits: ReturnType<typeof parseStrategyAudits> = [];
    let panel: ReturnType<typeof parseStrategyPanel> = null;
    let failed = false;
    try {
        const payload = await getStrategyVerdicts(20);
        audits = parseStrategyAudits(payload);
        panel = parseStrategyPanel(payload);
    } catch {
        failed = true;
    }
    const f = await getFormat();
    const nd = t('propicks.audit.nd');
    const num = (v: number | null) => (v === null ? nd : f.formatNumber(v, { maximumFractionDigits: 2 }));
    const pct = (v: number | null) => (v === null ? nd : f.formatPercent(v));
    // Último veredicto por estrategia (la lista llega más reciente primero),
    // ordenado por Sharpe con el riesgo y la consistencia a la vista.
    const latest = [...new Map(audits.map((a) => [a.key, a])).values()].sort(
        (a, b) => (a.metrics.sharpe === null ? 1 : 0) - (b.metrics.sharpe === null ? 1 : 0)
            || (b.metrics.sharpe ?? 0) - (a.metrics.sharpe ?? 0),
    );
    return (
        <main className="mx-auto w-full max-w-4xl space-y-4">
            <h1 className="flex items-center gap-1 text-xl font-semibold">{t('propicks.audit.title')}<InfoTip label={t('propicks.audit.title')}><p>{t('propicks.audit.intro')}</p></InfoTip></h1>
            {/* Índice del hub: Plan y Oportunidades DCA, los hijos de
                Estrategia del lateral. Sin nota interna de cobertura:
                lo que no está verificado no se le cuenta al usuario. */}
            <HubChildren hubHref="/propicks/estrategias" />
            {/* El error de carga va ANTES de objetivos: debajo del panel
                quedaba bajo el pliegue y la página parecía solo vacía. */}
            {failed ? (
                <div data-testid="audit-error">
                    <DegradedState
                        title={t('propicks.audit.loadError')}
                        description={t('propicks.audit.loadErrorHint')}
                        retryLabel={t('common.actions.retry')}
                    />
                </div>
            ) : null}
            {/* Objetivos financieros: tu plan antes que las estrategias
                auditadas. Vivían en Comunidad, donde no pintaban nada;
                el buscador los encuentra como «Objetivos financieros»
                (searchAliasKey en el catálogo). */}
            <FinancialGoalsPanel />
            {latest.length > 0 ? (
                <section className="rounded-xl border border-zinc-800 p-4 sm:p-5" data-testid="strategy-comparison">
                    <h2 className="text-lg font-semibold">{t('propicks.audit.comparison')}</h2>
                    <p className="mt-1 text-sm text-zinc-400">{t('propicks.audit.comparisonIntro')}</p>
                    <div className="mt-3 overflow-x-auto">
                        <table className="w-full text-left text-sm">
                            <thead>
                                <tr className="text-zinc-400">
                                    <th className="py-1 pr-3 font-medium">{t('propicks.audit.colStrategy')}</th>
                                    <th className="py-1 pr-3 font-medium">{t('propicks.audit.colSharpe')}</th>
                                    <th className="py-1 pr-3 font-medium">{t('propicks.audit.colReturn')}</th>
                                    <th className="py-1 pr-3 font-medium">{t('propicks.audit.colVol')}</th>
                                    <th className="py-1 pr-3 font-medium">{t('propicks.audit.colDd')}</th>
                                    <th className="py-1 pr-3 font-medium">{t('propicks.audit.colConsistency')}</th>
                                    <th className="py-1 pr-3 font-medium">{t('propicks.audit.colDeltaBenchmark')}</th>
                                    <th className="py-1 font-medium">{t('propicks.audit.colTurnover')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {latest.map((a) => (
                                    <tr key={a.key} className="border-t border-zinc-800">
                                        <td className="py-1.5 pr-3 font-medium">{a.key}</td>
                                        <td className="py-1.5 pr-3">{num(a.metrics.sharpe)}</td>
                                        <td className="py-1.5 pr-3">{pct(a.metrics.annualReturn)}</td>
                                        <td className="py-1.5 pr-3">{pct(a.metrics.vol)}</td>
                                        <td className="py-1.5 pr-3">{pct(a.metrics.maxDrawdown)}</td>
                                        <td className="py-1.5 pr-3">{pct(a.metrics.positiveMonths)}</td>
                                        <td className="py-1.5 pr-3">{num(a.sharpeDeltaBenchmark)}</td>
                                        <td className="py-1.5">{a.annualTurnover === null ? nd : t('propicks.audit.turnoverValue', { v: num(a.annualTurnover) })}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </section>
            ) : null}
            {failed ? null : audits.length === 0 ? (
                // Vacío discriminante en una fila: faltan series concretas,
                // no hay sesiones comunes, o los datos están listos y la
                // auditoría aún no ha corrido. Sin veredicto fingido y con
                // la siguiente acción útil al lado.
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-zinc-800 px-4 py-2" data-testid="audit-empty">
                    <p className="min-w-0 flex-1 text-sm text-zinc-300">
                        {panel?.ready && panel.commonSessions !== null && panel.from && panel.to
                            ? t('propicks.audit.emptyReady', {
                                sessions: f.formatNumber(panel.commonSessions),
                                from: f.formatDate(panel.from),
                                to: f.formatDate(panel.to),
                            })
                            : panel && panel.missing.length > 0 && !panel.missing.includes('fechas_comunes')
                                ? t('propicks.audit.emptyMissing', { series: panel.missing.join(', ') })
                                : panel
                                    ? t('propicks.audit.emptyCommonDates')
                                    : t('propicks.audit.empty')}
                    </p>
                    <Link className="inline-flex min-h-11 shrink-0 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href="/propicks?tab=oportunidades" prefetch={false}>
                        {t('nav.items.oportunidadesDca')}
                    </Link>
                    <Link className="inline-flex min-h-11 shrink-0 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href="/plan" prefetch={false}>
                        {t('nav.items.plan')}
                    </Link>
                    <Link className="inline-flex min-h-11 shrink-0 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href="/propicks?tab=backtest" prefetch={false}>
                        {t('propicks.audit.emptyBacktest')}
                    </Link>
                </div>
            ) : (
                audits.map((a) => <StrategyAuditCard audit={a} key={a.runKey} />)
            )}
        </main>
    );
}
