import type { Metadata } from 'next';
import Link from 'next/link';
import { getStrategyVerdicts } from '@/lib/actions/strategy-lab.actions';
import { StrategyAuditCard } from '@/components/strategyLab/StrategyAuditCard';
import { FinancialGoalsPanel } from '@/components/research/FinancialGoalsPanel';
import { parseStrategyAudits, parseStrategyPanel, type StrategyAudit } from '@/lib/research/strategy-audit';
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
    // /verdicts llega en orden de creación descendente; as_of es el corte
    // de datos. Como en compare_verdicts, la primera fila de cada clave
    // gana completa, aunque falten métricas o cambie el pre-registro.
    const latestByKey = new Map<string, StrategyAudit>();
    for (const audit of audits) {
        if (!latestByKey.has(audit.key)) latestByKey.set(audit.key, audit);
    }
    const latest = [...latestByKey.values()].sort(
        (a, b) => (a.metrics.sharpe === null ? 1 : 0) - (b.metrics.sharpe === null ? 1 : 0)
            || (b.metrics.sharpe ?? 0) - (a.metrics.sharpe ?? 0)
            || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0),
    );
    // Sin veredictos, el vacio que explica que falta (DTB3) va ANTES de
    // objetivos: debajo, en movil la primera pantalla era solo el panel
    // de objetivos vacio y la pagina parecia no decir nada de estrategias.
    // Con auditorias, objetivos primero como hasta ahora.
    // El panel describe los datos, no un veredicto. Si llega incompleto
    // tampoco podemos deducir que falten sesiones comunes.
    const noCommonDates = panel?.missing.includes('fechas_comunes');
    const missing = noCommonDates ? [] : panel?.missing ?? [];
    const coverage = panel?.ready && panel.commonSessions !== null && panel.commonSessions > 0 && panel.from && panel.to
        ? t('propicks.audit.emptyCoverage', {
            sessions: f.formatNumber(panel.commonSessions),
            from: f.formatMarketDate(panel.from),
            to: f.formatMarketDate(panel.to),
        })
        : null;
    const auditEmpty = !failed && audits.length === 0 ? (
        <div className="rounded-xl border border-zinc-800 p-4" data-testid="audit-empty">
            <div className="flex items-center gap-1">
                <p className="min-w-0 flex-1 text-sm font-medium text-zinc-200">
                    {coverage ? t('propicks.audit.emptyReady')
                        : noCommonDates ? t('propicks.audit.emptyCommonDates')
                        : missing.length ? t('propicks.audit.emptyMissing', { series: missing.join(', ') })
                        : t('propicks.audit.empty')}
                </p>
                <InfoTip label={t('propicks.audit.emptyHelp')}>
                    {missing.length > 0 ? (
                        <p>{missing.length === 1 && missing[0] === 'DTB3'
                            ? t('propicks.audit.emptyMissingInfoDtb3')
                            : t('propicks.audit.emptyMissingInfo')}</p>
                    ) : null}
                    <p>{t('propicks.audit.emptyHint')}</p>
                </InfoTip>
            </div>
            {coverage ? <p className="mt-1 text-balance text-sm tabular-nums text-zinc-400">{coverage}</p> : null}
            {/* Una sola siguiente accion, en chip a todo el ancho en
                movil: Plan y DCA ya estan en los accesos del hub,
                arriba; repetirlos aqui dejaba tres enlaces flotantes
                junto al texto. */}
            <Link className="mt-3 inline-flex min-h-11 w-full items-center justify-center rounded-lg border border-teal-500/40 px-4 text-sm font-medium text-teal-300 hover:border-teal-400 hover:text-teal-200 sm:w-auto" href="/propicks?tab=backtest" prefetch={false}>
                {t('propicks.audit.emptyBacktest')}
            </Link>
        </div>
    ) : null;
    return (
        <main className="mx-auto w-full min-w-0 max-w-4xl space-y-4">
            <h1 className="flex items-center gap-1 text-xl font-semibold">{t('propicks.audit.title')}<InfoTip label={t('propicks.audit.title')}><p>{t('propicks.audit.intro')}</p></InfoTip></h1>
            {/* Índice del hub: Plan y Oportunidades DCA, los hijos de
                Estrategia del lateral. Sin nota interna de cobertura:
                lo que no está verificado no se le cuenta al usuario. */}
            {/* Repartir el ancho según las etiquetas, no a partes iguales:
                a 320 px la cuadrícula recortaba DCA. Con texto ampliado,
                los enlaces pueden saltar de fila sin bloquear el gesto vertical. */}
            <div className="[&_ul]:flex-wrap [&_ul]:touch-auto [&_ul]:overflow-visible [&_ul]:pb-0 max-sm:[&_li]:flex-auto max-sm:[&_a]:w-full max-sm:[&_a]:justify-center max-sm:[&_a]:text-center max-sm:[&_a]:whitespace-normal max-sm:[&_a]:wrap-anywhere">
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
            {auditEmpty}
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
            {audits.map((a) => <StrategyAuditCard audit={a} key={a.runKey} />)}
        </main>
    );
}
