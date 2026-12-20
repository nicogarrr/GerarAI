import type { Metadata } from 'next';
import Link from 'next/link';
import { getStrategyVerdicts } from '@/lib/actions/strategy-lab.actions';
import { StrategyAuditCard } from '@/components/strategyLab/StrategyAuditCard';
import { StrategyAuditRunButton } from '@/components/strategyLab/StrategyAuditRunButton';
import { FinancialGoalsPanel } from '@/components/research/FinancialGoalsPanel';
import { parseStrategyAudits, parseStrategyPanel, parseStrategyRunAvailability, strategyVerdictKey, type StrategyAudit } from '@/lib/research/strategy-audit';
import { getFormat, getT } from '@/lib/i18n/server';
import { InfoTip } from '@/components/ui/info-tip';
import { DegradedState } from '@/components/ui/degraded-state';
import { HubChildren } from '@/components/layout/HubChildren';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

// Tabla solo en pantallas anchas (en móvil va la lista apilada): sin
// scroll horizontal ni columnas pegajosas.
const strategyColumn = 'text-left wrap-anywhere';
const metricColumn = '';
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
    // el paso que falta, que la auditoría se repite sola a diario y al arrancar,
    // la última sesión común y su frescura con motivo si va rezagada.
    // Nunca se inventa un veredicto ni una fecha.
    const lastSessionAge = (() => {
        if (!panel?.to || !/^\d{4}-\d{2}-\d{2}$/.test(panel.to)) return null;
        const days = Math.floor((Date.now() - Date.parse(`${panel.to}T00:00:00Z`)) / 86_400_000);
        if (!Number.isFinite(days) || days < 0) return null;
        return days === 0
            ? t('propicks.audit.emptyAgeToday')
            : t('propicks.audit.emptyAgeDays', { days: f.formatNumber(days) });
    })();
    const runAvailabilityMessage = runAvailability === null ? t('propicks.audit.runUnknown') : null;
    // Frescura con motivo: si la última sesión común tiene más de una
    // semana, se nombran las series rezagadas y por qué no entran datos
    // nuevos (sin clave Tiingo nadie actualiza los 7 ETF; con clave la
    // ingesta diaria está programada y el retraso es de la fuente).
    // Sin esto, series hasta el 7 dic se leían como «la página está
    // vieja» sin ninguna acción posible.
    const panelAgeDays = (() => {
        if (!panel?.to || !/^\d{4}-\d{2}-\d{2}$/.test(panel.to)) return null;
        const days = Math.floor((Date.now() - Date.parse(`${panel.to}T00:00:00Z`)) / 86_400_000);
        return Number.isFinite(days) && days >= 0 ? days : null;
    })();
    const staleNote = panelAgeDays !== null && panelAgeDays > 7 && panel?.to ? (
        <p className="mt-1 text-balance text-sm text-zinc-400" data-testid="strategy-stale-note">
            {t('propicks.audit.staleData', {
                date: f.formatMarketDate(panel.to),
                days: f.formatNumber(panelAgeDays),
                series: panel.lagging.length ? panel.lagging.join(', ') : t('propicks.audit.staleSeriesUnknown'),
            })}{' '}
            {panel.etfUpdate === 'sin_clave_tiingo'
                ? t('propicks.audit.staleNoKey')
                : panel.etfUpdate === 'programada'
                    ? t('propicks.audit.staleScheduled')
                    : t('propicks.audit.staleUnknownReason')}
        </p>
    ) : null;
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
            {staleNote}
            <p className="mt-1 text-balance text-sm text-zinc-400">{t('propicks.audit.autoNote')}</p>
            {runAvailability === false ? null : (
                <p className="mt-1 text-sm text-zinc-400">{runAvailabilityMessage ?? t('propicks.audit.runAvailable')}</p>
            )}
            {/* Una sola siguiente accion, en chip a todo el ancho en
                movil: Plan y DCA ya estan en los accesos del hub,
                arriba; repetirlos aqui dejaba tres enlaces flotantes
                junto al texto. */}
            <div className="mt-3 flex flex-wrap items-center gap-2">
                {/* El botón va siempre que el servidor permite ejecutar,
                    también con series faltantes declaradas: el lote es
                    idempotente y responde datos_pendientes nombrando las
                    series que faltan, en vez de dejar la página sin
                    ninguna acción posible. */}
                {runAvailability === true ? <StrategyAuditRunButton /> : null}
                <Link className="inline-flex min-h-11 items-center justify-center rounded-lg border border-zinc-700 px-4 text-sm font-medium text-zinc-300 hover:border-zinc-500 hover:text-zinc-100" href="/propicks?tab=backtest" prefetch={false}>
                    {t('propicks.audit.emptyBacktest')}
                </Link>
            </div>
        </div>
    ) : null;
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full min-w-0 max-w-4xl space-y-4">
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
            {/* Rampa para quien llega sin saber de estrategias: tres
                pasos llanos antes de las cifras, sin jerga. Solo sin
                auditorías: con veredictos ya en pantalla era una tarjeta
                de bienvenida permanente empujando la comparación. */}
            {!failed && audits.length === 0 ? (
            <section className="rounded-xl border border-zinc-800 p-4" data-testid="strategy-ramp" aria-labelledby="strategy-ramp-title">
                <h2 className="text-base font-semibold" id="strategy-ramp-title">{t('propicks.audit.rampTitle')}</h2>
                <ol className="mt-2 grid gap-2 text-sm leading-6 text-zinc-300 sm:grid-cols-3">
                    {[t('propicks.audit.rampStep1'), t('propicks.audit.rampStep2'), t('propicks.audit.rampStep3')].map((step) => (
                        <li key={step} className="rounded-lg border border-zinc-800 px-3 py-2">{step}</li>
                    ))}
                </ol>
            </section>
            ) : null}
            <FinancialGoalsPanel />
            {latest.length > 0 ? (
                <section className="rounded-xl border border-zinc-800 p-4 sm:p-5" data-testid="strategy-comparison">
                    <h2 className="text-lg font-semibold wrap-anywhere" id="strategy-comparison-title">{t('propicks.audit.comparison')}</h2>
                    <p className="mt-1 text-sm text-zinc-400">{t('propicks.audit.comparisonIntro')}</p>
                    <p className="mt-1 text-sm tabular-nums text-zinc-400" data-testid="strategy-audit-counts">{t('propicks.audit.counts', { strategies: f.formatNumber(latest.length), runs: f.formatNumber(audits.length) })}</p>
                    {panel?.to ? (
                        <p className="mt-1 text-sm tabular-nums text-zinc-400" data-testid="strategy-data-until">
                            {t('propicks.audit.dataUntil', { date: f.formatMarketDate(panel.to), age: lastSessionAge ?? t('propicks.audit.emptyAgeUnknown') })}
                        </p>
                    ) : null}
                    {staleNote}
                    {/* Re-auditar con datos nuevos sin salir de la pagina:
                        con el mismo panel el motor devuelve lo ya calculado. */}
                    <div className="mt-3">
                        {runAvailability === true ? <StrategyAuditRunButton />
                            : <p className="text-sm text-zinc-400">{runAvailabilityMessage}</p>}
                    </div>
                    {/* En móvil, lista apilada con cada cifra etiquetada:
                        la tabla ancha obligaba a scroll horizontal y las
                        columnas sin etiqueta no se entendían. En pantallas
                        anchas sigue la tabla, ya sin ancho mínimo forzado. */}
                    <ul className="mt-3 grid gap-3 sm:hidden" data-testid="strategy-comparison-mobile">
                        {latest.map((a) => (
                            <li key={a.key} className="rounded-lg border border-zinc-800 p-3">
                                <p className="font-semibold wrap-anywhere">{a.key}</p>
                                <p className="mt-1 text-sm font-medium text-zinc-200" data-testid="strategy-verdict-visible">{t('propicks.audit.verdict', { verdict: t(strategyVerdictKey(a.verdict)) })}</p>
                                <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-2 text-sm tabular-nums">
                                    {[
                                        [t('propicks.audit.colSharpe'), num(a.metrics.sharpe)],
                                        [t('propicks.audit.colReturn'), pct(a.metrics.annualReturn)],
                                        [t('propicks.audit.colVol'), pct(a.metrics.vol)],
                                        [t('propicks.audit.colDd'), pct(a.metrics.maxDrawdown)],
                                        [t('propicks.audit.colConsistency'), pct(a.metrics.positiveMonths)],
                                        [t('propicks.audit.colDeltaBenchmark'), num(a.sharpeDeltaBenchmark)],
                                        [t('propicks.audit.colTurnover'), a.annualTurnover === null ? nd : t('propicks.audit.turnoverValue', { v: num(a.annualTurnover) })],
                                    ].map(([label, value]) => (
                                        <div key={label} className="min-h-11">
                                            <dt className="text-zinc-400">{label}</dt>
                                            <dd className="font-medium">{value}</dd>
                                        </div>
                                    ))}
                                </dl>
                            </li>
                        ))}
                    </ul>
                    <div className="mt-3 hidden sm:block">
                        <table
                            aria-labelledby="strategy-comparison-title"
                            className="w-full border-separate border-spacing-0 text-right text-sm tabular-nums [&_th]:px-1 [&_th]:py-1.5 [&_th]:font-medium"
                        >
                            <thead>
                                <tr className="text-zinc-400">
                                    <th scope="col" className={strategyColumn}>{t('propicks.audit.colStrategy')}</th>
                                    <th scope="col" className={strategyColumn}>{t('propicks.audit.colVerdict')}</th>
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
                                        <td className="py-1.5 px-1 text-left font-medium" data-testid="strategy-verdict-visible">{t(strategyVerdictKey(a.verdict))}</td>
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
            {/* Densidad progresiva: arriba el resumen llano y la
                comparación; el detalle experto (pre-registro, DSR,
                comprobaciones) tras desplegable, misma pantalla. */}
            {latest.length > 0 ? (
                <details className="rounded-xl border border-zinc-800 p-4" data-testid="strategy-audit-detail">
                    <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
                        {t('propicks.audit.detailTitle')}
                    </summary>
                    <div className="mt-3 grid gap-4">
                        {latest.map((a) => <StrategyAuditCard audit={a} key={a.runKey} />)}
                    </div>
                </details>
            ) : null}
            {history.length > 0 ? (
                <details className="rounded-xl border border-zinc-800 p-4" data-testid="strategy-audit-history">
                    <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
                        {t('propicks.audit.history', { count: f.formatNumber(history.length) })}
                    </summary>
                    <div className="mt-3 grid gap-4">
                        {history.map((a) => <StrategyAuditCard audit={a} key={a.runKey} />)}
                    </div>
                </details>
            ) : null}
        </main>
    );
}
