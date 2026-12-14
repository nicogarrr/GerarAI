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
        <main className="mx-auto w-full min-w-0 max-w-4xl space-y-4">
            <h1 className="flex items-center gap-1 text-xl font-semibold">{t('propicks.audit.title')}<InfoTip label={t('propicks.audit.title')}><p>{t('propicks.audit.intro')}</p></InfoTip></h1>
            {/* Índice del hub: Plan y Oportunidades DCA, los hijos de
                Estrategia del lateral. Sin nota interna de cobertura:
                lo que no está verificado no se le cuenta al usuario. */}
            {/* En móvil los accesos ocupan el ancho en dos columnas: como
                chips sueltos quedaban flotando junto al título. */}
            <div className="[&_a]:w-full [&_a]:justify-center [&_ul]:grid [&_ul]:grid-cols-2 sm:[&_a]:w-auto sm:[&_ul]:flex">
                <HubChildren hubHref="/propicks/estrategias" compact />
            </div>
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
            {/* Objetivos financieros: tu plan antes que los veredictos
                de auditoria. Vivían en Comunidad, donde no pintaban nada;
                el buscador los encuentra como «Objetivos financieros»
                (searchAliasKey en el catálogo). */}
            <FinancialGoalsPanel />
            {latest.length > 0 ? (
                <section className="rounded-xl border border-zinc-800 p-4 sm:p-5" data-testid="strategy-comparison">
                    <h2 className="text-lg font-semibold">{t('propicks.audit.comparison')}</h2>
                    <p className="mt-1 text-sm text-zinc-400">{t('propicks.audit.comparisonIntro')}</p>
                    <div className="mt-3 overflow-x-auto">
                        <table className="w-full min-w-[640px] text-left text-sm tabular-nums">
                            <thead>
                                <tr className="text-zinc-400">
                                    <th className="whitespace-nowrap py-1 pr-3 font-medium">{t('propicks.audit.colStrategy')}</th>
                                    <th className="whitespace-nowrap py-1 pr-3 font-medium">{t('propicks.audit.colSharpe')}</th>
                                    <th className="whitespace-nowrap py-1 pr-3 font-medium">{t('propicks.audit.colReturn')}</th>
                                    <th className="whitespace-nowrap py-1 pr-3 font-medium">{t('propicks.audit.colVol')}</th>
                                    <th className="whitespace-nowrap py-1 pr-3 font-medium">{t('propicks.audit.colDd')}</th>
                                    <th className="whitespace-nowrap py-1 pr-3 font-medium">{t('propicks.audit.colConsistency')}</th>
                                    <th className="whitespace-nowrap py-1 pr-3 font-medium">{t('propicks.audit.colDeltaBenchmark')}</th>
                                    <th className="whitespace-nowrap py-1 font-medium">{t('propicks.audit.colTurnover')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {latest.map((a) => (
                                    <tr key={a.key} className="border-t border-zinc-800">
                                        <td className="whitespace-nowrap py-1.5 pr-3 font-medium">{a.key}</td>
                                        <td className="whitespace-nowrap py-1.5 pr-3">{num(a.metrics.sharpe)}</td>
                                        <td className="whitespace-nowrap py-1.5 pr-3">{pct(a.metrics.annualReturn)}</td>
                                        <td className="whitespace-nowrap py-1.5 pr-3">{pct(a.metrics.vol)}</td>
                                        <td className="whitespace-nowrap py-1.5 pr-3">{pct(a.metrics.maxDrawdown)}</td>
                                        <td className="whitespace-nowrap py-1.5 pr-3">{pct(a.metrics.positiveMonths)}</td>
                                        <td className="whitespace-nowrap py-1.5 pr-3">{num(a.sharpeDeltaBenchmark)}</td>
                                        <td className="whitespace-nowrap py-1.5">{a.annualTurnover === null ? nd : t('propicks.audit.turnoverValue', { v: num(a.annualTurnover) })}</td>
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
                <div className="rounded-xl border border-zinc-800 p-4" data-testid="audit-empty">
                    <p className="flex items-center gap-1 text-sm font-medium text-zinc-200">
                        <span className="min-w-0">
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
                        </span>
                        {/* Qué falta exactamente, qué desbloquea y qué
                            aparecerá cuando exista la auditoría, en la (i):
                            el detalle largo no ocupa la pantalla en móvil. */}
                        <InfoTip label={t('propicks.audit.title')}>
                            {panel && panel.missing.length > 0 && !panel.missing.includes('fechas_comunes') ? (
                                <p>{panel.missing.length === 1 && panel.missing[0] === 'DTB3'
                                    ? t('propicks.audit.emptyMissingInfoDtb3')
                                    : t('propicks.audit.emptyMissingInfo')}</p>
                            ) : null}
                            <p>{t('propicks.audit.emptyHint')}</p>
                        </InfoTip>
                    </p>
                    {/* Una sola siguiente accion, en chip a todo el ancho en
                        movil: Plan y DCA ya estan en los accesos del hub,
                        arriba; repetirlos aqui dejaba tres enlaces flotantes
                        junto al texto. */}
                    <Link className="mt-3 inline-flex min-h-11 w-full items-center justify-center rounded-lg border border-teal-500/40 px-4 text-sm font-medium text-teal-300 hover:border-teal-400 hover:text-teal-200 sm:w-auto" href="/propicks?tab=backtest" prefetch={false}>
                        {t('propicks.audit.emptyBacktest')}
                    </Link>
                </div>
            ) : (
                audits.map((a) => <StrategyAuditCard audit={a} key={a.runKey} />)
            )}
        </main>
    );
}
