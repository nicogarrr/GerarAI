import { randomUUID } from 'node:crypto';
import type { Metadata } from 'next';
import Link from 'next/link';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Suspense, type ReactNode } from 'react';
import { ResearchSectionContent } from '@/components/research/DeferredResearchSection';
import ResearchRateLimited from '@/components/research/ResearchRateLimited';
import { Skeleton } from '@/components/ui/skeleton';
import { BeaSection } from '@/components/calendar/BeaIndicators';
import { CensusSection } from '@/components/calendar/CensusIndicators';
import { CpiEffectsSection } from '@/components/calendar/CpiEffectsIndicators';
import { FedLiquiditySection } from '@/components/calendar/FedLiquidityIndicators';
import { OecdSection } from '@/components/calendar/OecdIndicators';
import { SofrIorbSection } from '@/components/calendar/SofrIorbIndicators';
import { SofrSection } from '@/components/calendar/SofrIndicators';
import { TreasuryAuctionsSection } from '@/components/calendar/TreasuryAuctionsIndicators';
import { TreasurySection } from '@/components/calendar/TreasuryIndicators';
import { BlsSection } from '@/components/calendar/BlsIndicators';
import { WorldBankSection } from '@/components/calendar/WorldBankIndicators';
import { CotSection } from '@/components/calendar/CotIndicators';
import { EcbSection } from '@/components/calendar/EcbIndicators';
import { EurostatSection } from '@/components/calendar/EurostatIndicators';
import { MacroEventRow, SourceBadge } from '@/components/calendar/MacroEventRow';
import { CalendarEmptyState, CalendarInfoTip, CalendarSectionHeading } from '@/components/calendar/CalendarSectionHeading';
import {
    getBeaIndicators,
    getCensusIndicators,
    getCpiEffectsIndicators,
    getFedLiquidityIndicators,
    getSofrIndicators,
    getSofrIorbIndicators,
    getTreasuryAuctionsIndicators,
    getTreasuryIndicators,
    getOecdIndicators,
    getBlsIndicators,
    getWorldBankIndicators,
    getCotIndicators,
    getEcbIndicators,
    getEightKDigest,
    getEurostatIndicators,
    getMacroEvents,
} from '@/lib/actions/macro-calendar.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { researchRateLimitWaitSeconds } from '@/lib/research/rate-limit';
import { eightKExcerptCoverage, eightKItemTitle, eightKMatchingLabel, eightKReason } from '@/lib/calendar/eight-k-text';
import { formatClockTime } from '@/lib/format';
import { getT, getFormat } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { macroEventText, macroSourceName } from '@/lib/calendar/macro-text';
import { dedupeEightKEntries, dedupeMacroEvents } from '@/lib/calendar/macro-events-dedupe';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('calendar.meta.macroTitle', 'calendar.meta.macroDescription');
}

type PageProps = { searchParams: Promise<{ macro?: string; k8?: string }> };

function pageNumber(value: string | undefined): number {
    const parsed = Number(value);
    return Number.isInteger(parsed) && parsed >= 1 && parsed <= 1000 ? parsed : 1;
}

function Pager({ page, size, total, param, other, ti }: {
    page: number; size: number; total: number; param: 'macro' | 'k8'; other: number; ti: TFunction;
}) {
    const pages = Math.max(1, Math.ceil(total / size));
    if (pages === 1 || page > pages) return null;
    const href = (target: number) => {
        const query = new URLSearchParams({ [param]: String(target), [param === 'macro' ? 'k8' : 'macro']: String(other) });
        return `/macro-calendar?${query.toString()}`;
    };
    const section = param === 'macro' ? ti('calendar.macro.macroTitle') : ti('calendar.macro.k8Title');
    const cls = 'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg text-sm text-gray-300 hover:bg-gray-800 sm:px-3';
    return (
        <nav aria-label={`${ti('calendar.macro.pagerAria')}: ${section}`} className="mt-4 grid grid-cols-[auto_1fr_auto] items-center gap-2 text-sm text-gray-400 sm:flex">
            {page > 1 && (
                <Link className={cls} href={href(page - 1)}>
                    <ChevronLeft aria-hidden="true" className="size-5 sm:hidden" />
                    <span className="max-sm:sr-only">{ti('calendar.macro.pagerPrev')}</span>
                </Link>
            )}
            <span className="col-start-2 text-center">{ti('calendar.macro.pagerPage', { page: String(page), pages: String(pages) })}</span>
            {page < pages && (
                <Link className={cls} href={href(page + 1)}>
                    <ChevronRight aria-hidden="true" className="size-5 sm:hidden" />
                    <span className="max-sm:sr-only">{ti('calendar.macro.pagerNext')}</span>
                </Link>
            )}
        </nav>
    );
}

// Una reserva por fuente, no el gráfico de ~690 px de la ficha de empresa.
// Cada indicador llega por separado, sin retener la agenda ni los 8-K.
function Indicator({ build }: { build: () => Promise<ReactNode> }) {
    return (
        <Suspense fallback={<Skeleton className="h-28 w-full motion-reduce:animate-none" aria-hidden="true" />}>
            <ResearchSectionContent build={build} />
        </Suspense>
    );
}

type PrimaryResult<T> = { data: T | null; waitSeconds: number };

async function readPrimary<T>(read: Promise<T>): Promise<PrimaryResult<T>> {
    try {
        return { data: await read, waitSeconds: 0 };
    } catch (error) {
        const waitSeconds = researchRateLimitWaitSeconds(error);
        if (waitSeconds !== null) return { data: null, waitSeconds };
        if (isBackendUnavailableError(error)) return { data: null, waitSeconds: 0 };
        throw error;
    }
}

// El backend devuelve el total real pero no corrige el offset de un
// enlace antiguo. El tramo puede caducar sin que desaparezca el conjunto.
function pageExpired({ total, page, page_size }: { total: number; page: number; page_size: number }) {
    return total > 0 && (page - 1) * page_size >= total;
}

function SectionOffline({ title, href, ti }: { title: string; href?: string; ti: TFunction }) {
    return (
        <div role="status" className="mt-3 rounded-lg border border-gray-800 bg-surface-1 p-4 text-sm text-gray-300">
            <p>{ti('ui.system.unavailable', { feature: title })}</p>
            {href ? (
                <a href={href} className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                    {ti('common.actions.retry')}
                </a>
            ) : null}
        </div>
    );
}

async function PrimaryFeeds({
    primaryRead, macroPage, k8Page, retryHref, ti, f,
}: {
    primaryRead: Promise<[
        PrimaryResult<Awaited<ReturnType<typeof getMacroEvents>>>,
        PrimaryResult<Awaited<ReturnType<typeof getEightKDigest>>>,
    ]>;
    macroPage: number;
    k8Page: number;
    retryHref: string;
    ti: TFunction;
    f: Awaited<ReturnType<typeof getFormat>>;
}) {
    const [macroResult, digestResult] = await primaryRead;
    const macro = macroResult.data;
    const digest = digestResult.data;
    // Reintentar recarga ambos feeds. Durante un 429 solo hay un botón y
    // espera el mayor plazo, para no volver a disparar el feed aún limitado.
    const waitSeconds = Math.max(macroResult.waitSeconds, digestResult.waitSeconds);
    // Un fallo de ambos feeds no implica que también hayan caído los
    // indicadores independientes. Conserva los bloques y un solo reintento.
    const bothPrimaryUnavailable = !macro && !digest;
    const sources = macro?.sources ?? [];
    const down = sources.filter((s) => s.status === 'unavailable');
    // Copia guardada vencida: parcial, pero su aviso es la fecha de
    // lectura, no «no cubre todo el rango» (eso es otra cobertura).
    const staleSources = sources.filter((s) => s.stale);
    const short = sources.filter((s) => s.status === 'partial' && !s.stale);
    // Próximos de verdad y sin duplicar: fuera eventos anteriores al inicio
    // del rango declarado por el backend y repetidos. La identidad es
    // fecha + título normalizado (dedupeMacroEvents): la misma publicación
    // servida por dos fuentes con otra clase, sin hora o con el título en
    // otra grafía ya no se pinta dos veces, y se queda la copia completa.
    const from = macro?.from;
    const macroRaw = (Array.isArray(macro?.events) ? macro.events : [])
        .filter((event) => !/^\d{4}-\d{2}-\d{2}$/.test(from ?? '') || event.date >= (from ?? ''));
    const sortTime = (time: string | null) => formatClockTime(time, '99:99', 'es');
    const macroEvents = dedupeMacroEvents(macroRaw)
        // Sin hora, al final de su día: antes '' ordenaba primero y un
        // evento sin hora tapaba la publicación de las 08:30.
        .sort((a, b) => a.date.localeCompare(b.date) || sortTime(a.time_et).localeCompare(sortTime(b.time_et)));
    const macroGrouped = macroRaw.length - macroEvents.length;
    // El mismo 8-K servido dos veces (id o URL SEC repetidos) tampoco.
    const digestRaw = Array.isArray(digest?.items) ? digest.items : [];
    const digestItems = dedupeEightKEntries(digestRaw);
    const digestGrouped = digestRaw.length - digestItems.length;
    const macroDegraded = macro?.status === 'unavailable' || macro?.status === 'partial' || down.length > 0 || short.length > 0 || staleSources.length > 0;
    const excerptCoverage = eightKExcerptCoverage(digestItems);

    return (
        <>
            {waitSeconds > 0 ? <ResearchRateLimited key={randomUUID()} waitSeconds={waitSeconds} inline /> : null}

            <section aria-labelledby="macro-title">
                <CalendarSectionHeading
                    id="macro-title"
                    title={ti('calendar.macro.macroTitle')}
                    alert={down.length > 0 || short.length > 0 || staleSources.length > 0}
                    alertLabel={ti('calendar.notices.alertLabel')}
                >
                    {/* Conteos siempre que haya agenda, en neutro: eventos
                        de la página sobre el total y fuentes con datos
                        sobre el total. Si la agenda cayó pero los 8-K
                        responden (macro null), no hay conteo que declarar:
                        el cuerpo ya dice «no disponible» con reintento y
                        la cabecera no debe tumbar la página entera. */}
                    {macro ? (
                        <p className="tabular-nums">
                            {ti('calendar.macro.countsLine', {
                                shown: macroEvents.length,
                                total: macro.total,
                                ok: sources.filter((source) => source.status !== 'unavailable').length,
                                sources: sources.length,
                            })}
                        </p>
                    ) : null}
                    {(down.length > 0 || short.length > 0 || staleSources.length > 0) && (macroEvents.length > 0 || (macro && pageExpired(macro))) ? (
                        <>
                            {down.length > 0 ? (
                                <p role="status">{ti('calendar.macro.sourcesDown', { names: down.map((s) => macroSourceName(s.name, f.locale)).join(', ') })}</p>
                            ) : null}
                            {short.length > 0 ? (
                                <p role="status">{ti('calendar.macro.sourcesPartial', { names: short.map((s) => macroSourceName(s.name, f.locale)).join(', ') })}</p>
                            ) : null}
                            {staleSources.map((s) => (
                                <p key={s.name} role="status">{ti('calendar.macro.sourcesStale', { name: macroSourceName(s.name, f.locale), date: f.formatMarketDate(s.fetched_at) })}</p>
                            ))}
                        </>
                    ) : null}
                </CalendarSectionHeading>
                {!macro ? (
                    <SectionOffline title={ti('calendar.macro.macroTitle')} href={waitSeconds ? undefined : retryHref} ti={ti} />
                ) : macroEvents.length === 0 && pageExpired(macro) ? (
                    <CalendarEmptyState
                        message={ti('calendar.macro.pageExpired')}
                        retryLabel={ti('calendar.macro.firstPage')}
                        retryHref={waitSeconds ? null : `/macro-calendar?macro=1&k8=${k8Page}#macro-title`}
                    />
                ) : macroEvents.length === 0 ? (
                    // Nunca en blanco ni «sin eventos» inventado: con cobertura
                    // degradada el vacío se declara en el cuerpo, con el motivo
                    // (qué fuentes faltan) y reintento; solo con cobertura sana
                    // se afirma que no hay eventos próximos.
                    <CalendarEmptyState
                        message={macroDegraded
                            ? [
                                down.length > 0 ? ti('calendar.macro.sourcesDown', { names: down.map((s) => macroSourceName(s.name, f.locale)).join(', ') }) : null,
                                short.length > 0 ? ti('calendar.macro.sourcesPartial', { names: short.map((s) => macroSourceName(s.name, f.locale)).join(', ') }) : null,
                                ...staleSources.map((s) => ti('calendar.macro.sourcesStale', { name: macroSourceName(s.name, f.locale), date: f.formatMarketDate(s.fetched_at) })),
                            ].filter(Boolean).join(' ') || ti('calendar.macro.emptyMacroUnavailable')
                            : ti('calendar.macro.emptyMacro')}
                        retryLabel={ti('common.actions.retry')}
                        retryHref={waitSeconds ? null : retryHref}
                    />
                ) : (
                    <>
                    <p className="mt-3 text-sm text-gray-400" role="status">
                        {ti('calendar.macro.showingPage', { n: macroEvents.length })}
                        {macroGrouped > 0 ? ` ${ti('calendar.macro.groupedDuplicates', { n: macroGrouped })}` : ''}
                        {macro.page === 1 && macroEvents[0] ? ` ${ti('calendar.macro.nextEvent', { date: f.formatMarketDate(macroEvents[0].date), title: macroEventText(macroEvents[0].title, f.locale) })}` : ''}
                    </p>
                    <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                        {macroEvents.map((event) => (
                            <MacroEventRow key={`${event.kind}-${event.date}-${event.time_et ?? ''}-${event.title}`} event={event} dateLabel={f.formatMarketDate(event.date)} ti={ti} locale={f.locale} />
                        ))}
                    </ul>
                    </>
                )}
                {macro ? <Pager page={macro.page} size={macro.page_size} total={macro.total} param="macro" other={k8Page} ti={ti} /> : null}
            </section>

            <section aria-labelledby="k8-title">
                <CalendarSectionHeading id="k8-title" title={ti('calendar.macro.k8Title')}>
                    <p>{ti('calendar.macro.k8Note')}</p>
                    {excerptCoverage ? (
                        <p>
                            {excerptCoverage === 'all'
                                ? ti('calendar.macro.excerptsAll')
                                : excerptCoverage === 'some'
                                  ? ti('calendar.macro.excerptsSome')
                                  : ti('calendar.macro.excerptsNone')}
                        </p>
                    ) : null}
                </CalendarSectionHeading>
                {!digest ? (
                    <SectionOffline title={ti('calendar.macro.k8Title')} href={waitSeconds || bothPrimaryUnavailable ? undefined : retryHref} ti={ti} />
                ) : digestItems.length === 0 && pageExpired(digest) ? (
                    <CalendarEmptyState
                        message={ti('calendar.macro.pageExpired')}
                        retryLabel={ti('calendar.macro.firstPage')}
                        retryHref={waitSeconds ? null : `/macro-calendar?macro=${macroPage}&k8=1#k8-title`}
                    />
                ) : digestItems.length === 0 ? (
                    <CalendarEmptyState
                        message={eightKReason(digest.reason, f.locale) ?? ti('calendar.macro.k8EmptyDefault')}
                        retryLabel={ti('common.actions.retry')}
                        retryHref={waitSeconds ? null : retryHref}
                    />
                ) : (
                    <>
                    <p className="mt-3 text-sm text-gray-400" role="status">
                        {ti('calendar.macro.showingPage', { n: digestItems.length })}
                        {digestGrouped > 0 ? ` ${ti('calendar.macro.groupedDuplicates', { n: digestGrouped })}` : ''}
                    </p>
                    <ul className="mt-3 flex flex-col gap-3">
                        {digestItems.map((entry) => (
                            <li key={entry.document_id} className="rounded-xl border border-gray-800 p-3">
                                <div className="flex flex-wrap items-center gap-3">
                                    <Link href={`/research/${encodeURIComponent(entry.ticker)}`} className="inline-flex min-h-11 min-w-11 items-center text-base font-semibold text-gray-100 hover:text-teal-300">{entry.ticker}</Link>
                                    <span className="text-sm text-gray-400">{entry.company}</span>
                                    <span className="text-sm text-gray-500">{entry.filed_at ? f.formatMarketDate(entry.filed_at) : ti('calendar.macro.dateUnavailable')}</span>
                                    {entry.matching.map((m) => (
                                        <span key={m} className="rounded bg-gray-800 px-1.5 py-0.5 text-xs text-gray-300">{eightKMatchingLabel(m, entry.items, f.locale)}</span>
                                    ))}
                                    <SourceBadge>{ti('calendar.macro.official')}</SourceBadge>
                                    {entry.status === 'insufficient_data' && entry.reason?.trim() ? (
                                        <CalendarInfoTip label={`${entry.ticker} · ${ti('calendar.macro.k8Title')}`} alert alertLabel={ti('calendar.notices.alertLabel')}>
                                            <p>{eightKReason(entry.reason, f.locale)}</p>
                                        </CalendarInfoTip>
                                    ) : null}
                                    <a className="ml-auto inline-flex min-h-11 min-w-11 items-center text-xs text-teal-300 hover:underline" href={entry.source_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.secDocument')}</a>
                                </div>
                                {entry.items.length > 0 ? (
                                    <ul className="mt-3 flex flex-col gap-3">
                                        {entry.items.map((item) => (
                                            <li key={item.code}>
                                                <p className="text-sm font-medium text-gray-200">{eightKItemTitle(item, f.locale)}</p>
                                                {item.excerpts.filter(({ text }) => text.trim()).map((excerpt) => (
                                                    <blockquote key={excerpt.chunk_id + excerpt.text} lang="en" className="mt-1 border-l-2 border-gray-700 pl-3 text-sm leading-6 text-gray-400">{excerpt.text}</blockquote>
                                                ))}
                                            </li>
                                        ))}
                                    </ul>
                                ) : null}
                            </li>
                        ))}
                    </ul>
                    </>
                )}
                {digest ? <Pager page={digest.page} size={digest.page_size} total={digest.total} param="k8" other={macroPage} ti={ti} /> : null}
            </section>

        </>
    );
}

export default async function MacroCalendarPage({ searchParams }: PageProps) {
    const [ti, f, params] = await Promise.all([getT(), getFormat(), searchParams]);
    const macroPage = pageNumber(params.macro);
    const k8Page = pageNumber(params.k8);
    // Agenda y 8-K comparten la política de reintento, no el render inicial.
    // Los indicadores que ya respondieron salen aunque esa pareja siga en vuelo.
    const retryHref = macroPage === 1 && k8Page === 1
        ? '/macro-calendar'
        : `/macro-calendar?${new URLSearchParams({ macro: String(macroPage), k8: String(k8Page) })}`;
    const primaryRead = Promise.all([
        readPrimary(getMacroEvents(macroPage)),
        readPrimary(getEightKDigest(k8Page)),
    ]);
    const eurostatRead = getEurostatIndicators().catch(() => null);
    const ecbRead = getEcbIndicators().catch(() => null);
    const cotRead = getCotIndicators().catch(() => null);
    const beaRead = getBeaIndicators().catch(() => null);
    const censusRead = getCensusIndicators().catch(() => null);
    const treasuryRead = getTreasuryIndicators().catch(() => null);
    const sofrRead = getSofrIndicators().catch(() => null);
    const worldBankRead = getWorldBankIndicators().catch(() => null);
    const oecdRead = getOecdIndicators().catch(() => null);
    const blsRead = getBlsIndicators().catch(() => null);
    const fedLiquidityRead = getFedLiquidityIndicators().catch(() => null);
    const sofrIorbRead = getSofrIorbIndicators().catch(() => null);
    const cpiEffectsRead = getCpiEffectsIndicators().catch(() => null);
    const treasuryAuctionsRead = getTreasuryAuctionsIndicators().catch(() => null);

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-8 wrap-anywhere">
            <header className="border-b border-gray-800 pb-5">
                <p className="text-sm font-semibold uppercase text-teal-300">{ti('calendar.macro.kicker')}</p>
                <h1 className="mt-1 text-2xl font-bold tracking-tight text-gray-100 sm:text-3xl sm:tracking-normal">{ti('calendar.macro.headerTitle')}</h1>
            </header>
            <Suspense fallback={<div role="status" aria-busy="true">{ti('common.states.loading')}</div>}>
                <PrimaryFeeds primaryRead={primaryRead} macroPage={macroPage} k8Page={k8Page} retryHref={retryHref} ti={ti} f={f} />
            </Suspense>

            <Indicator build={async () => <EurostatSection
                data={await eurostatRead}
                ti={ti}
                locale={f.locale}
                formatValue={(value) => f.formatNumber(value, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />

            <Indicator build={async () => <EcbSection
                data={await ecbRead}
                ti={ti}
                locale={f.locale}
                formatValue={(value) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />

            <Indicator build={async () => <CotSection
                data={await cotRead}
                ti={ti}
                locale={f.locale}
                formatValue={(value) => f.formatNumber(value, { maximumFractionDigits: 0 })}
            />} />

            <Indicator build={async () => <BeaSection
                data={await beaRead}
                ti={ti}
                formatValue={(value) => f.formatNumber(value, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
                formatLevel={(value) => f.formatNumber(value, { maximumFractionDigits: 0 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />

            <Indicator build={async () => <CensusSection
                data={await censusRead}
                ti={ti}
                formatNumber={(value) => f.formatNumber(value, { maximumFractionDigits: 0 })}
                formatMoneyUsd={(value) => f.formatMoney(value, 'USD', { maximumFractionDigits: 0 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />

            <Indicator build={async () => <TreasurySection
                data={await treasuryRead}
                ti={ti}
                formatValue={(value) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />

            <Indicator build={async () => <SofrSection
                data={await sofrRead}
                ti={ti}
                formatValue={(value) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                formatDailyValue={(value) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />

            <Indicator build={async () => <WorldBankSection
                data={await worldBankRead}
                ti={ti}
                formatValue={(group, value) =>
                    group === 'wb_pib' || group === 'wb_poblacion'
                        // Magnitudes de 10^12/10^7: compactas, no 13 dígitos.
                        ? f.formatCompact(value, { maximumFractionDigits: 2 })
                        : f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            />} />

            <Indicator build={async () => <OecdSection
                data={await oecdRead}
                ti={ti}
                formatValue={(value) => f.formatNumber(value, { minimumFractionDigits: 1, maximumFractionDigits: 2 })}
            />} />

            <Indicator build={async () => <BlsSection
                data={await blsRead}
                ti={ti}
                formatValue={(id, value) =>
                    f.formatNumber(value, id === 'bls_empleo'
                        ? { minimumFractionDigits: 0, maximumFractionDigits: 0 }
                        : id === 'bls_cpi'
                            ? { minimumFractionDigits: 2, maximumFractionDigits: 2 }
                            : { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
            />} />

            <Indicator build={async () => <FedLiquiditySection
                data={await fedLiquidityRead}
                ti={ti}
                formatValue={(value) => f.formatNumber(value, { maximumFractionDigits: 0 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />

            <Indicator build={async () => <SofrIorbSection
                data={await sofrIorbRead}
                ti={ti}
                formatPct={(value) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                formatSpread={(value) => f.formatNumber(value, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />

            <Indicator build={async () => <CpiEffectsSection
                data={await cpiEffectsRead}
                ti={ti}
                formatValue={(value) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                formatMonth={(period) => f.formatMarketDate(`${period}-01`, { month: 'long', year: 'numeric' })}
            />} />

            <Indicator build={async () => <TreasuryAuctionsSection
                data={await treasuryAuctionsRead}
                ti={ti}
                formatRate={(value) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                formatMoneyUsd={(value) => f.formatMoney(value, 'USD', { maximumFractionDigits: 0 })}
                formatDate={(iso) => f.formatMarketDate(iso)}
            />} />
        </main>
    );
}
