import type { Metadata } from 'next';
import Link from 'next/link';
import { getStrategyVerdicts } from '@/lib/actions/strategy-lab.actions';
import { StrategyAuditCard } from '@/components/strategyLab/StrategyAuditCard';
import { StrategyAuditRunButton } from '@/components/strategyLab/StrategyAuditRunButton';
import { FinancialGoalsPanel } from '@/components/research/FinancialGoalsPanel';
import { parseStrategyAudits, parseStrategyPanel, parseStrategyRunAvailability, type StrategyAudit } from '@/lib/research/strategy-audit';
import { getFormat, getT } from '@/lib/i18n/server';
import { InfoTip } from '@/components/ui/info-tip';
import { DegradedState } from '@/components/ui/degraded-state';
import { HubChildren } from '@/components/layout/HubChildren';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

// Se desplazan columnas completas, sin que la clave tape el signo de las cifras.
// Con texto muy ampliado se libera la primera columna si solo cabe una cifra.
const strategyColumn = '@min-[10rem]:sticky left-0 z-10 min-w-(--key-width) max-w-(--key-width) bg-surface-1 text-left wrap-anywhere';
const metricColumn = '@min-[10rem]:snap-start min-w-[calc((100cqw-var(--key-width))/var(--columns))]';
const metricCell = 'whitespace-nowrap py-1.5 px-1';

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return { title: t('propicks.audit.title'), description: t('propicks.audit.intro') };
}

export default async function EstrategiasPage() {
    const t = await getT();
    let audits: ReturnType<typeof parseStrategyAudits> = [];
    let panel: ReturnType<typeof parseStrategyPanel> = null;
    let failed = false;
    let runAvailability: boolean | null = null;
    try {
        const payload = await getStrategyVerdicts(20);
        audits = parseStrategyAudits(payload);
        panel = parseStrategyPanel(payload);
        runAvailability = parseStrategyRunAvailability(payload);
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
    const latestRunKeys = new Set([...latestByKey.values()].map((a) => a.runKey));
    const history = audits.filter((a) => !latestRunKeys.has(a.runKey));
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
    // Qué falta y cuándo: sin veredictos no basta «datos listos». Se dice
    // el paso que falta (ejecutar la auditoría con pre-registro; no hay
    // corrida programada, así que no se promete fecha), la última sesión
    // común y su frescura. Nunca se inventa un veredicto ni una fecha.
    const lastSessionAge = (() => {
        if (!panel?.to || !/^\d{4}-\d{2}-\d{2}$/.test(panel.to)) return null;
        const days = Math.floor((Date.now() - Date.parse(`${panel.to}T00:00:00Z`)) / 86_400_000);
        if (!Number.isFinite(days) || days < 0) return null;
        return days === 0
            ? t('propicks.audit.emptyAgeToday')
            : t('propicks.audit.emptyAgeDays', { days: f.formatNumber(days) });
    })();
    const runAvailabilityMessage = runAvailability === false ? t('propicks.audit.runDisabled')
        : runAvailability === null ? t('propicks.audit.runUnknown') : null;
    const emptyNext = coverage && panel?.to
        ? t('propicks.audit.emptyReadyNext', {
            date: f.formatMarketDate(panel.to),
            age: lastSessionAge ?? t('propicks.audit.emptyAgeUnknown'),
        })
        : noCommonDates
            ? t('propicks.audit.emptyCommonDatesNext')
            : missing.length
                ? t('propicks.audit.emptyMissingNext')
                : t('propicks.audit.emptyUnknownNext');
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
            <p className="mt-1 text-balance text-sm text-zinc-400">{emptyNext}</p>
            {coverage || !panel ? <p className="mt-1 text-sm text-zinc-400">{runAvailabilityMessage ?? t('propicks.audit.runAvailable')}</p> : null}
            {/* Una sola siguiente accion, en chip a todo el ancho en
                movil: Plan y DCA ya estan en los accesos del hub,
                arriba; repetirlos aqui dejaba tres enlaces flotantes
                junto al texto. */}
            <div className="mt-3 flex flex-wrap items-center gap-2">
                {/* Sin panel (respuesta incompleta) tampoco callejon: el
                    servidor confirma que se puede ejecutar y el lote
                    declara datos_pendientes si faltan series. Con faltas
                    declaradas no se ofrece. */}
                {(coverage || !panel) && runAvailability === true ? <StrategyAuditRunButton /> : null}
                <Link className="inline-flex min-h-11 items-center justify-center rounded-lg border border-zinc-700 px-4 text-sm font-medium text-zinc-300 hover:border-zinc-500 hover:text-zinc-100" href="/propicks?tab=backtest" prefetch={false}>
                    {t('propicks.audit.emptyBacktest')}
                </Link>
            </div>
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
                    <h2 className="text-lg font-semibold wrap-anywhere" id="strategy-comparison-title">{t('propicks.audit.comparison')}</h2>
                    <p className="mt-1 text-sm text-zinc-400">{t('propicks.audit.comparisonIntro')}</p>
                    <p className="mt-1 text-sm tabular-nums text-zinc-400" data-testid="strategy-audit-counts">{t('propicks.audit.counts', { strategies: latest.length, runs: audits.length })}</p>
                    {/* Re-auditar con datos nuevos sin salir de la pagina:
                        con el mismo panel el motor devuelve lo ya calculado. */}
                    <div className="mt-3">
                        {runAvailability === true ? <StrategyAuditRunButton />
                            : <p className="text-sm text-zinc-400">{runAvailabilityMessage}</p>}
                    </div>
                    <div
                        className="@container scroll-affordance-x -mx-3 mt-3 snap-x snap-mandatory scroll-pl-(--key-width) overflow-x-auto [--key-width:min(clamp(6rem,33vw,13rem),41vw)] sm:mx-0"
                        role="region"
                        aria-labelledby="strategy-comparison-title"
                        tabIndex={0}
                    >
                        <table
                            aria-labelledby="strategy-comparison-title"
                            className="w-full min-w-[640px] border-separate border-spacing-0 text-right text-sm tabular-nums
                                [--columns:1] @min-[17rem]:[--columns:2] @min-[25rem]:[--columns:3] @min-[34rem]:[--columns:4]
                                @min-[40rem]:[--columns:5] @min-[45rem]:[--columns:6] @min-[50rem]:[--columns:7]
                                [&_th]:px-1 [&_th]:py-1.5 [&_th]:font-medium"
                        >
                            <thead>
                                <tr className="text-zinc-400">
                                    <th scope="col" className={strategyColumn}>{t('propicks.audit.colStrategy')}</th>
                                    <th scope="col" className={metricColumn}>{t('propicks.audit.colSharpe')}</th>
                                    <th scope="col" className={metricColumn}>{t('propicks.audit.colReturn')}</th>
                                    <th scope="col" className={metricColumn}>{t('propicks.audit.colVol')}</th>
                                    <th scope="col" className={metricColumn}>{t('propicks.audit.colDd')}</th>
                                    <th scope="col" className={metricColumn}>{t('propicks.audit.colConsistency')}</th>
                                    <th scope="col" className={metricColumn}>{t('propicks.audit.colDeltaBenchmark')}</th>
                                    <th scope="col" className={metricColumn}>{t('propicks.audit.colTurnover')}</th>
                                </tr>
                            </thead>
                            <tbody className="[&_tr>*]:border-t [&_tr>*]:border-zinc-800">
                                {latest.map((a) => (
                                    <tr key={a.key}>
                                        <th scope="row" className={strategyColumn}>
                                            {a.key.split(/(?<=_)/).map((part, i) => <span key={i}>{part}<wbr /></span>)}
                                        </th>
                                        <td className={metricCell}>{num(a.metrics.sharpe)}</td>
                                        <td className={metricCell}>{pct(a.metrics.annualReturn)}</td>
                                        <td className={metricCell}>{pct(a.metrics.vol)}</td>
                                        <td className={metricCell}>{pct(a.metrics.maxDrawdown)}</td>
                                        <td className={metricCell}>{pct(a.metrics.positiveMonths)}</td>
                                        <td className={metricCell}>{num(a.sharpeDeltaBenchmark)}</td>
                                        <td className={metricCell}>{a.annualTurnover === null ? nd : t('propicks.audit.turnoverValue', { v: num(a.annualTurnover) })}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </section>
            ) : null}
            {/* Solo la ultima corrida de cada estrategia a la vista: las
                anteriores repetian la misma tarjeta y enterraban el
                veredicto vigente. Quedan plegadas, contadas. */}
            {latest.map((a) => <StrategyAuditCard audit={a} key={a.runKey} />)}
            {history.length > 0 ? (
                <details className="rounded-xl border border-zinc-800 p-4" data-testid="strategy-audit-history">
                    <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
                        {t('propicks.audit.history', { count: history.length })}
                    </summary>
                    <div className="mt-3 grid gap-4">
                        {history.map((a) => <StrategyAuditCard audit={a} key={a.runKey} />)}
                    </div>
                </details>
            ) : null}
        </main>
    );
}
