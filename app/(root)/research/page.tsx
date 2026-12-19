import { Suspense } from 'react';
import { createSsrTimer } from '@/lib/home/ssr-timing';
import { cachedClassification } from '@/lib/research/classification-cache';
import { classificationCacheScope, classificationMode, visibleNeedsFullSnapshot } from '@/lib/research/classification-source';
import { classificationBlocksRender } from '@/lib/research/classification-gate';
import { afterGate } from '@/lib/research/after-gate';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import {
    researchValuabilityReason,
    researchValuabilityReasonLabel,
    type ResearchNotValuableReason,
} from '@/lib/research/coverage-state';
import type { Metadata } from 'next';
import Link from 'next/link';
import { FileSearch } from 'lucide-react';

import { getResearchCompanySnapshots, getResearchCompanySnapshotsLean, getResearchDashboard, getResearchPortfolioPositions, type ResearchCompanySnapshotLean } from '@/lib/actions/research.actions';
import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { portfolioMembership } from '@/lib/research/portfolio-membership';
import { getExtendedQuotes, getWatchlistState } from '@/lib/actions/watchlist.actions';
import BackendOffline from '@/components/system/BackendOffline';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import WorkProductButton from '@/components/work-products/WorkProductButton';
import { changeToneClass, formatDate, formatNumber, isValidCurrencyCode } from '@/lib/format';
import type { Formatters } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import type { TranslateFn } from '@/lib/i18n/translate';
import { Badge } from '@/components/ui/badge';
import { Explained } from '@/components/ui/explained';
import { Skeleton } from '@/components/ui/skeleton';
import { EmptyLink, EmptyState } from '@/components/ui/empty-state';
import { TimedFallback } from '@/components/ui/degraded-state';
import { PageHeader } from '@/components/ui/page-header';
import { HubChildren } from '@/components/layout/HubChildren';
import { LinkPendingIndicator } from '@/components/layout/LinkPendingIndicator';
import { Panel } from '@/components/ui/panel';
import { hasSectorIndustry, sectorIndustryLine } from '@/lib/labels';
import { sortCompaniesByRelevance } from '@/lib/research/relevance';
import { pageNumbers } from '@/lib/knowledge/library-search';
import { fetchInBatches } from '@/lib/research/snapshots';
import { readSnapshotBatches, recoverVisibleSnapshots, type SnapshotPressure, type SnapshotRead } from '@/lib/research/load-snapshots';
import { readVisibleSnapshotFallback } from '@/lib/research/snapshot-fallback';
import { fetchDatedChanges, type DatedChange } from '@/lib/market/dated-change';
import CanonicalCutoffLine from '@/components/common/CanonicalCutoffLine';
import { canonicalCutoff } from '@/lib/market/canonical-cutoff';
import { mergeIndexPrices } from '@/lib/research/index-price';
import { retryOnceOnUnavailable } from '@/lib/research/dashboard-retry';
import {
    researchIndexCoverage,
    researchIndexMargin,
    researchIndexMarginWithheld,
    researchIndexRating,
    type ResearchIndexSnapshot,
    type ResearchMargin,
    type ResearchMarginWithheld,
} from '@/lib/research/index-metrics';
import {
    filterResearchIndex,
    filterResearchIndexScope,
    firstSearchParam,
    paginateResearchIndex,
    parseIndexPage,
    parseResearchIndexScope,
    parseResearchIndexSort,
    researchIndexHref,
    researchIndexShowsControls,
    sortResearchIndex,
    type ResearchIndexScope,
    type ResearchIndexSort,
} from '@/lib/research/index-filter';

export const dynamic = 'force-dynamic';

/** Plazo del esqueleto del registro antes de declarar el fallo con
 *  reintento: 10 s, no los 15 s genéricos (auditoría móvil 14-dic:
 *  >15 s de esqueleto sin texto). Si los datos llegan después, React
 *  sustituye el aviso por las tarjetas igual. */
const RESEARCH_INDEX_TIMEOUT_MS = 10_000;
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
        title: t('research.indexMetaTitle'),
        description: t('research.indexMetaDescription'),
    };
}

/**
 * El registro de empresas (`/api/companies`) solo trae la ficha de la empresa,
 * así que el rating y la fecha de la última tesis salen de su snapshot. Se
 * piden en llamadas batch (`/api/companies/snapshots?tickers=...`, queries
 * agregadas por IN en el backend).
 *
 * Presupuesto de carga: el orden por relevancia necesita saber qué empresas
 * tienen tesis (`/api/companies/thesis-tickers`, una query DISTINCT) y el
 * recuento de «Valorables» exige clasificar esas empresas. Se piden SUS
 * snapshots en lotes del tope del endpoint (50). Las tarjetas reutilizan el
 * snapshot completo; los huecos visibles pueden usar un fallback acotado.
 */
const SNAPSHOT_BATCH_SIZE = 50;

/** Ratings persistidos por el backend (mismo mapa que la ficha); el texto sale de research.rating.*. */
const RATING_KEYS = {
    buy: 'research.rating.buy',
    accumulate: 'research.rating.accumulate',
    overweight: 'research.rating.overweight',
    hold: 'research.rating.hold',
    underweight: 'research.rating.underweight',
    trim: 'research.rating.trim',
    sell: 'research.rating.sell',
    avoid: 'research.rating.avoid',
    watch: 'research.rating.watch',
    // Ratings del motor de tesis (thesis_service._rating): eje de valoracion,
    // no de recomendacion.
    attractive: 'research.rating.attractive',
    expensive: 'research.rating.expensive',
    incomplete_price: 'research.rating.incompletePrice',
    blocked: 'research.rating.blocked',
    insufficient_data: 'research.rating.insufficientData',
    quema_de_caja: 'researchShared.cashBurn.badge',
} as const;

const SORT_OPTIONS = [
    { key: 'relevance', label: 'research.sort.relevance' },
    { key: 'margin', label: 'research.sort.margin' },
    { key: 'valuation', label: 'research.sort.valuation' },
    { key: 'coverage', label: 'research.sort.coverage' },
] as const;

type Dashboard = Awaited<ReturnType<typeof getResearchDashboard>>;
type Company = Dashboard['companies'][number];
type CompanySnapshot = Awaited<ReturnType<typeof getResearchCompanySnapshots>>['snapshots'][string];
type DatedMap = Record<string, DatedChange>;

type CompanyRow = {
    ticker: string;
    name: string;
    company: Company;
    /** null = la empresa existe en el registro pero aún no tiene research. */
    snapshot: CompanySnapshot | null;
    /** true = el snapshot no se pudo leer (backend intermitente). */
    unreadable: boolean;
    /** null = valorable; si no, el motivo exacto que se pinta en la tarjeta. */
    reason: ResearchNotValuableReason | null;
    margin: ResearchMargin | null;
    /** Motivo de retención si el margen no se publica (fuera de banda, etc.). */
    marginWithheld: ResearchMarginWithheld | null;
    /** Margen numérico para el orden; null si no hay convención conocida. */
    marginValue: number | null;
    rating: string | null;
    coverage: number | null;
    /** Posición en el orden por relevancia (tesis > cartera > watchlist > resto). */
    relevance: number;
};

function normalizeTicker(ticker: string): string {
    return ticker.trim().toUpperCase();
}

function ratingLabel(value: string | null | undefined, t: TranslateFn): string {
    if (!value) return t('research.noRating');
    return Object.hasOwn(RATING_KEYS, value) ? t(RATING_KEYS[value as keyof typeof RATING_KEYS]) : value.replaceAll('_', ' ');
}

/**
 * Snapshots de una lista de tickers en lotes del tope del endpoint, con el
 * fallo de un lote aislado: sus tarjetas se marcan no leídas y las demás
 * conservan su detalle. `missing` (ticker sin company en el registro) también
 * se declara no legible, nunca se fabrica un snapshot vacío.
 */
async function loadSnapshots(tickers: string[]): Promise<SnapshotRead<CompanySnapshot>> {
    const unique = [...new Set(tickers.map(normalizeTicker).filter(Boolean))];
    return readSnapshotBatches(unique, SNAPSHOT_BATCH_SIZE, fetchInBatches, getResearchCompanySnapshots, normalizeTicker);
}

/**
 * Igual que loadSnapshots pero con el endpoint lean: solo tesis, valoración y
 * modelo (clasificar). Sus snapshots NO llevan research_health ni conteos:
 * tienen su propio tipo y nunca se pintan; las tarjetas piden el completo.
 */
async function loadSnapshotsLean(tickers: string[]): Promise<SnapshotRead<ResearchCompanySnapshotLean>> {
    const unique = [...new Set(tickers.map(normalizeTicker).filter(Boolean))];
    return readSnapshotBatches(unique, SNAPSHOT_BATCH_SIZE, fetchInBatches, getResearchCompanySnapshotsLean, normalizeTicker);
}

function buildRow(
    company: Company,
    snapshot: CompanySnapshot | ResearchCompanySnapshotLean | null,
    unreadable: boolean,
    hasThesis: boolean,
    relevance: number,
): CompanyRow {
    const base = { ticker: company.ticker, name: company.name, company, relevance };
    if (unreadable) {
        return {
            ...base,
            snapshot: null,
            unreadable: true,
            reason: null,
            margin: null,
            marginWithheld: null,
            marginValue: null,
            rating: null,
            coverage: null,
        };
    }
    if (!snapshot) {
        // La lista de tesis dice que esta empresa debería tener snapshot: si no
        // llegó, se declara no legible en vez de inventar «sin tesis».
        if (hasThesis) {
            return {
                ...base,
                snapshot: null,
                unreadable: true,
                reason: null,
                margin: null,
                marginWithheld: null,
                marginValue: null,
                rating: null,
                coverage: null,
            };
        }
        return {
            ...base,
            snapshot: null,
            unreadable: false,
            reason: 'no_thesis',
            margin: null,
            marginWithheld: null,
            marginValue: null,
            rating: null,
            coverage: null,
        };
    }
    const reasonValue = researchValuabilityReason(snapshot as ResearchIndexSnapshot);
    // Una sola verdad de publicabilidad: si el motivo dice «valoración no
    // publicable» (o tesis/modelo sin publicar), la tarjeta no pinta a la
    // vez un margen —negativo o no— ni ordena por él. El margen solo existe
    // en la fila cuando la empresa es valorable.
    const margin = reasonValue === 'valuable'
        ? researchIndexMargin(snapshot as ResearchIndexSnapshot)
        : null;
    return {
        ...base,
        // Solo el snapshot completo se pinta: el lean (sin research_health) clasifica y no entra en tarjetas.
        snapshot: 'research_health' in snapshot ? snapshot : null,
        unreadable: false,
        reason: reasonValue === 'valuable' ? null : reasonValue,
        margin,
        marginWithheld: researchIndexMarginWithheld(snapshot as ResearchIndexSnapshot),
        marginValue: margin?.value ?? null,
        rating: researchIndexRating(snapshot as ResearchIndexSnapshot),
        coverage: researchIndexCoverage(snapshot as ResearchIndexSnapshot),
    };
}

/** Antigüedad de la tesis en días; fecha ilegible = 0 (no se inventa aviso). */
function thesisAgeDays(createdAt: string | null | undefined): number {
    const parsed = createdAt ? Date.parse(createdAt) : Number.NaN;
    return Number.isFinite(parsed) ? Math.floor((Date.now() - parsed) / 86_400_000) : 0;
}

/**
 * Una fila del índice: ticker, nombre, cobertura del research, valoración y
 * precio de sesión. Jerarquía de cifras: precio y margen mandan (text-lg /
 * text-base en negrita), la variación acompaña y versión, capas y fecha de
 * sesión quedan como meta secundaria; la tarjeta es densa para que las 20
 * de la página no conviertan el índice en un scroll sin fin.
 */
function CompanyCard({
    row,
    t,
    fmt,
    locale,
    dated,
    priceTimedOut = false,
    latestSessionDate = null,
}: {
    row: CompanyRow;
    t: TranslateFn;
    fmt: Formatters;
    locale: Locale;
    /** undefined = precio todavía en vuelo; null = sin cierre comparable. */
    dated: DatedChange | null | undefined;
    /** true = el lote de precios agotó su presupuesto: el N/D es por lentitud, no por ausencia. */
    priceTimedOut?: boolean;
    /** Sesión más reciente de la rejilla: un cierre anterior no es comparable con ella. */
    latestSessionDate?: string | null;
}) {
    const { company, snapshot, unreadable, reason, margin, marginWithheld, rating } = row;
    const health = snapshot?.research_health;
    const thesis = snapshot?.latest_thesis ?? null;
    const sectorLine = sectorIndustryLine(company.sector, company.industry, locale);
    const price = dated?.price ?? null;
    const change = dated?.changePercent ?? null;
    const pricePending = dated === undefined;

    return (
        <li>
            {/* A24-2: la tarjeta ya no es un solo enlace: las explicaciones
                a un toque (Explained, <button>) no pueden vivir dentro de
                un enlace (interactivo dentro de interactivo). Enlaza la
                cabecera ticker/nombre; meta y precio quedan fuera. */}
            <div className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-3.5 transition-colors hover:border-teal-500/40 hover:bg-surface-2/40">
            <Link
                className="block"
                href={`/research/${encodeURIComponent(company.ticker)}`}
                // Sin prefetch: la página muestra hasta 40 tarjetas y cada
                // prefetch dispara el render RSC completo de la ficha (la
                // vista más cara: varios workspaces de backend por render).
                // Medido en prod 5-nov-2026: 18 peticiones _rsc por carga
                // del índice; con la VM al límite eso multiplica la CPU por
                // fichas que quizá no se abran. Al pulsar, la navegación
                // tarda lo mismo que hoy el prefetch.
                prefetch={false}
            >
                <div className="flex items-center gap-3">
                    {/* Mismo logo con cadena de fuentes y fallback a iniciales
                        que cartera, watchlist y cabecera de ficha. */}
                    <CompanyLogo ticker={company.ticker} loading="lazy" name={company.name || company.ticker} className="size-10 shrink-0 rounded-lg" />
                    <div className="min-w-0">
                        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                            <span className="text-base font-semibold text-gray-100">{company.ticker}</span>
                            {/* line-clamp trunca visualmente: el title devuelve el texto
                                completo al usuario visual (hover), no solo al lector de pantalla. */}
                            <span className="min-w-0 line-clamp-1 text-sm text-gray-400" title={company.name}>{company.name}</span>
                        </div>
                        {hasSectorIndustry(company.sector, company.industry) ? (
                            <p className="mt-1 line-clamp-1 text-xs text-gray-500" title={sectorLine}>
                                {sectorLine}
                            </p>
                        ) : null}
                    </div>
                </div>
            </Link>
                <div className="mt-2.5 flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                        {unreadable ? (
                            <span className="text-xs text-gray-400">{t('research.unreadable')}</span>
                        ) : !snapshot ? (
                            <span className="text-xs text-gray-500">{t('research.noResearch')}</span>
                        ) : (
                            <>
                                {reason ? (
                                    <Explained className="text-xs text-gray-500" explanation={t('research.reasonTitle')}>
                                        {researchValuabilityReasonLabel(reason, t)}
                                    </Explained>
                                ) : null}
                                {rating ? <Badge>{ratingLabel(rating, t)}</Badge> : null}
                                {margin ? (
                                    <Explained className="text-base font-bold tabular-nums text-gray-100" explanation={t('research.marginTitle')}>
                                        {t('research.margin', {
                                            pct: `${margin.capped ? '≤ ' : ''}${fmt.formatPercent(margin.displayValue, { digits: 1, signDisplay: 'always' })}`,
                                        })}
                                        {margin.indicative ? ` · ${t('research.marginIndicative')}` : ''}
                                    </Explained>
                                ) : reason ? null : (
                                    // Sin margen publicado el motivo va visible
                                    // siempre, no solo fuera de banda: un margen
                                    // ausente sin explicación junto a «Tesis sin
                                    // publicar» se lee como dato perdido
                                    // (auditoría 14-dic), no como retención.
                                    <Explained className="text-xs text-gray-500" explanation={t('research.marginTitle')}>
                                        {marginWithheld === 'out_of_band'
                                            ? t('research.marginOutOfBand')
                                            : marginWithheld === 'unknown_convention'
                                              ? t('research.marginUnknownConvention')
                                              : t('research.marginMissing')}
                                    </Explained>
                                )}
                                {thesis ? (
                                    <span className="text-xs text-gray-500">
                                        v{formatNumber(thesis.version, undefined, undefined, locale)} · {formatDate(thesis.created_at, undefined, undefined, locale)}
                                        {/* Frescura: pasada la vigencia del backend
                                            (THESIS_MAX_AGE_DAYS = 180) la tesis ya no
                                            es la cifra vigente; la fecha sola no lo
                                            decía y el margen se leía como de hoy. */}
                                        {thesisAgeDays(thesis.created_at) > 180 ? (
                                            <span className="font-medium text-gray-400"> · {t('research.labels.stale')}</span>
                                        ) : null}
                                    </span>
                                ) : null}
                                <Explained className="text-xs text-gray-500" explanation={t('research.layersTitle')}>
                                    {t('research.layersAvailable', { score: formatNumber(health?.score, undefined, undefined, locale) })}
                                </Explained>
                            </>
                        )}
                    </div>
                    <div className="shrink-0 text-right">
                        {pricePending ? (
                            <>
                                <Skeleton className="ml-auto h-5 w-16" />
                                <Skeleton className="ml-auto mt-1 h-4 w-12" />
                            </>
                        ) : price === null ? (
                            // N/D compacto con motivo: sin precio no hay
                            // variación ni sesión que declarar, pero sí por
                            // qué falta (sin cierre registrado frente a
                            // lectura lenta que agotó el presupuesto).
                            <p className="text-xs text-gray-500">
                                {t('research.priceMissing')}
                                <span className="block">{t(priceTimedOut ? 'research.priceSlowReason' : 'research.priceMissingReason')}</span>
                            </p>
                        ) : (
                            <>
                                <p className="font-mono text-lg font-bold tabular-nums text-gray-100">
                                    {isValidCurrencyCode(dated?.currency)
                                        ? fmt.formatPrice(price, dated?.currency)
                                        : fmt.formatNumber(price)}
                                </p>
                                {change === null ? (
                                    // Dos N/D distintos: cierre de una sesión
                                    // anterior a la última de la rejilla (la
                                    // variación sería de otro día) frente a
                                    // sesión vigente sin cierre previo
                                    // comparable. El motivo genérico los
                                    // mezclaba y parecía dato perdido.
                                    <p className="text-xs text-gray-500">{t(
                                        dated?.date && latestSessionDate && dated.date < latestSessionDate
                                            ? 'research.changeStaleReason'
                                            : 'research.changeMissingReason',
                                    )}</p>
                                ) : (
                                    <p className={`font-mono text-sm font-semibold tabular-nums ${changeToneClass(change)}`}>
                                        {fmt.formatPercent(change, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                    </p>
                                )}
                                {/* La fecha de sesión siempre visible junto al
                                    precio: un cierre del 11-dic no puede leerse
                                    como precio de hoy. Si la comparación salta
                                    más que un fin de semana largo, se declara
                                    contra qué sesión va la variación. */}
                                <p className="mt-1 text-xs text-gray-500">
                                    {dated?.date
                                        ? dated.previousDate && change !== null
                                            && (Date.parse(dated.date) - Date.parse(dated.previousDate)) > 4 * 86_400_000
                                            ? t('researchShared.sessionDateVs', {
                                                date: fmt.formatMarketDate(dated.date),
                                                previous: fmt.formatMarketDate(dated.previousDate),
                                            })
                                            : t('researchShared.sessionDate', { date: fmt.formatMarketDate(dated.date) })
                                        : t('research.dateMissing')}
                                </p>
                            </>
                        )}
                    </div>
                </div>
            </div>
        </li>
    );
}

function CompanyGrid({
    rows,
    t,
    fmt,
    locale,
    dated,
    pricePending = false,
    priceTimedOut = false,
}: {
    rows: CompanyRow[];
    t: TranslateFn;
    fmt: Formatters;
    locale: Locale;
    dated: DatedMap | null;
    pricePending?: boolean;
    priceTimedOut?: boolean;
}) {
    // Una sola fecha de corte canónica declarada, la misma que en
    // Explorar, watchlist e Inicio: antes esta rejilla solo avisaba si
    // había más de una sesión y juzgaba la variación contra la sesión
    // más reciente DE LA REJILLA, así que una página entera de cierres
    // viejos se leía como foto vigente y el mismo cierre parecía de
    // otro día en cada superficie. Cada tarjeta sigue declarando su
    // sesión; la cabecera cuenta cuántas están en el corte, cuántas
    // son anteriores y cuántas no declaran sesión.
    const sessionValues = !pricePending && dated
        ? rows.map((row) => dated[normalizeTicker(row.company.ticker)]?.date ?? null)
        : [];
    const cutoff = canonicalCutoff(sessionValues);
    const latestSessionDate = cutoff.cutoff;
    // Ancho de escritorio (W17): tercera columna real a partir de xl,
    // en línea con el esqueleto de loading.tsx, que ya usa xl:grid-cols-3.
    return (
        <>
        {sessionValues.length > 0 ? (
            <div className="mb-3" data-testid="research-mixed-sessions">
                <CanonicalCutoffLine locale={locale} summary={cutoff} />
            </div>
        ) : null}
        <ul className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
            {rows.map((row) => (
                <CompanyCard
                    key={row.company.ticker}
                    dated={pricePending ? undefined : dated?.[normalizeTicker(row.company.ticker)] ?? null}
                    priceTimedOut={priceTimedOut}
                    latestSessionDate={latestSessionDate}
                    fmt={fmt}
                    locale={locale}
                    row={row}
                    t={t}
                />
            ))}
        </ul>
        </>
    );
}

type Classification = SnapshotRead<CompanySnapshot | ResearchCompanySnapshotLean>;

function deriveValuable(thesisCompanies: Company[], classification: Classification) {
    const valuableTickers = new Set<string>();
    let unreadableClassified = 0;
    for (const company of thesisCompanies) {
        const ticker = normalizeTicker(company.ticker);
        const snapshot = classification.snapshots[ticker];
        if (!snapshot || classification.unreadable.has(ticker)) {
            unreadableClassified += 1;
            continue;
        }
        if (researchValuabilityReason(snapshot as ResearchIndexSnapshot) === 'valuable') {
            valuableTickers.add(ticker);
        }
    }
    return { valuableTickers, unreadableClassified };
}

/**
 * Nota de recuento parcial con el conteo real de leídas/total y reintento:
 * «no se pudieron leer todas» sin cifras no distingue 700/729 de 50/729, y
 * sin reintento la única salida era recargar a mano sin saber si servía
 * (la clasificación degradada no se cachea: reintentar re-lee de verdad).
 */
function ScopePartialNote({
    read,
    total,
    retryHref,
    fmt,
    t,
}: {
    read: number;
    total: number;
    retryHref: string;
    fmt: Formatters;
    t: TranslateFn;
}) {
    return (
        <p className="mb-3 text-xs text-gray-500" role="status">
            {t('research.scopePartialCounts', {
                read: fmt.formatNumber(read),
                total: fmt.formatNumber(total),
            })}{' '}
            {/* Ancla nativa, no <Link>: el destino es la MISMA URL y un Link
                del App Router a la misma ruta es un no-op / refresco suave
                que no re-ejecuta limpio las lecturas del servidor (mismo
                motivo que el reintento de BackendOffline); la carga completa
                sí re-lee la clasificación degradada, que no se cachea. */}
            <a className="font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200" href={retryHref}>
                {t('research.scopePartialRetry')}
            </a>
        </p>
    );
}

/**
 * Contador de la pestaña «valuable» cuando la clasificación NO bloquea el
 * render: llega por streaming. El esqueleto es un marcador, nunca un 0 falso.
 */
async function ValuableCount({
    classificationPromise,
    thesisCompanies,
    retryHref,
    fmt,
    t,
    mode,
}: {
    classificationPromise: Promise<Classification>;
    thesisCompanies: Company[];
    retryHref: string;
    fmt: Formatters;
    t: TranslateFn;
    mode: 'count' | 'note';
}) {
    // Sin abandono a los 15 s: la clasificación son ~15 lotes lean en
    // oleadas de 3 tras los snapshots visibles, y en frío pasa de ese
    // plazo de sobra; abandonar pintaba «Valorables N/D» + «Recuento
    // parcial» aunque la lectura terminara bien segundos después y el
    // resultado quedara cacheado para la siguiente visita (test con
    // sesión 16-dic). La espera está acotada por el timeout de cada lote
    // (8 s) y el esqueleto declara que el conteo viene; N/D queda solo
    // para cuando la clasificación FALLA, no para cuando tarda.
    const classification = await classificationPromise.catch((): null => null);
    if (!classification) return mode === 'count'
        ? <span title={t('research.scopePartial')}>{fmt.na}</span>
        : <ScopePartialNote fmt={fmt} read={0} retryHref={retryHref} t={t} total={thesisCompanies.length} />;
    const { valuableTickers, unreadableClassified } = deriveValuable(thesisCompanies, classification);
    const partial = unreadableClassified > 0;
    if (mode === 'note') return partial ? (
        <ScopePartialNote
            fmt={fmt}
            read={thesisCompanies.length - unreadableClassified}
            retryHref={retryHref}
            t={t}
            total={thesisCompanies.length}
        />
    ) : null;
    return (
        <span title={partial ? t('research.scopePartial') : undefined}>
            {fmt.formatNumber(valuableTickers.size)}
            {partial ? '*' : ''}
        </span>
    );
}

/** Repinta la página visible cuando llega el lote único de precios. */
async function PricedCompanyGrid({
    rows,
    t,
    fmt,
    locale,
    datedPromise,
}: {
    rows: CompanyRow[];
    t: TranslateFn;
    fmt: Formatters;
    locale: Locale;
    datedPromise: Promise<DatedMap>;
}) {
    // Presupuesto propio: el esqueleto de precio no puede quedar eterno si
    // el lote de cierres se cuelga (móvil 14-dic: >15 s en el registro).
    // 4 s, como el bloque no crítico de Explorar: pasado el plazo la
    // tarjeta declara precio N/D por lentitud (motivo distinto de «sin
    // cierre registrado»); la lectura sigue en vuelo y calienta la caché.
    const result = await Promise.race([
        datedPromise.then((dated) => ({ dated, timedOut: false })).catch(() => ({ dated: {} as DatedMap, timedOut: false })),
        new Promise<{ dated: DatedMap; timedOut: boolean }>((resolve) => {
            setTimeout(() => resolve({ dated: {}, timedOut: true }), 4_000);
        }),
    ]);
    return <CompanyGrid dated={result.dated} fmt={fmt} locale={locale} priceTimedOut={result.timedOut} rows={rows} t={t} />;
}

function ResearchIndexSkeleton({ t }: { t: TranslateFn }) {
    return (
        <>
            {/* Texto visible, no solo esqueleto mudo: en móvil el registro
                tardó >15 s y la pantalla parecía muerta. */}
            <p className="mb-3 text-sm text-gray-400" role="status">
                {t('common.states.loading')} {t('research.registryTitle')}
            </p>
            <ol aria-hidden="true" className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {[0, 1, 2, 3, 4, 5].map((i) => (
                <li className="rounded-xl border border-gray-700/50 bg-surface-1 p-3.5" key={i}>
                    <div className="flex items-center gap-3">
                        <Skeleton className="size-10 shrink-0 rounded-lg" />
                        <div className="min-w-0 flex-1 space-y-2">
                            <Skeleton className="h-4 w-24 max-w-full" />
                            <Skeleton className="h-3 w-40 max-w-full" />
                        </div>
                    </div>
                    <Skeleton className="mt-3 h-4 w-32 max-w-full" />
                </li>
            ))}
            </ol>
        </>
    );
}

async function ResearchIndexSection({
    query,
    requestedPage,
    scope,
    sort,
}: {
    query: string;
    requestedPage: number;
    scope: ResearchIndexScope;
    sort: ResearchIndexSort;
}) {
    // Solo observabilidad (lib/home/ssr-timing.ts): atribuye el TTFB de la pagina.
    const ssr = createSsrTimer();
    const t = await ssr.measure('i18n', () => getT());
    const fmt = await ssr.measure('format', () => getFormat());
    const locale = await ssr.measure('locale', () => getLocale());
    // Las lecturas de contexto del usuario (cartera, watchlist) no dependen del
    // dashboard: se lanzan a la vez en vez de esperar a que termine el
    // dashboard. allSettled distingue «vacío» de «no se pudo leer»: el contador
    // de «Mis empresas» no puede afirmar cero si una de las dos lecturas cayó.
    const userContext = (async () => {
        return Promise.allSettled([
            getResearchPortfolioPositions(),
            getWatchlistState(),
        ]);
    })();
    // Evita un rechazo sin manejar si el dashboard falla antes de esperarlo.
    userContext.catch(() => undefined);
    let dashboard: Dashboard;
    try {
        // Al entrar, un fallo transitorio del motor pintaba «desconectado»
        // y el auto-retry del cliente lo recuperaba segundos después:
        // un reintento en servidor antes de declarar el motor caído.
        dashboard = await ssr.measure('dashboard', () =>
            retryOnceOnUnavailable(getResearchDashboard, isBackendUnavailableError),
        );
    } catch (error) {
        if (isBackendUnavailableError(error)) {
            return <BackendOffline feature="Research" retryHref="/research" />;
        }
        throw error;
    }
    const { companies, thesisTickers } = dashboard;

    // Contexto del usuario para el ámbito y el orden por relevancia. Degradación
    // honesta: una lectura fallida degrada su bucket a «resto» y marca el
    // contador como parcial, nunca fabrica pertenencia a cartera o watchlist.
    const [portfolioResult, watchlistResult] = await ssr.measure('user-context', () => userContext);
    const portfolioOk = portfolioResult.status === 'fulfilled';
    const portfolioPositions = portfolioOk ? portfolioResult.value : [];
    const watchlistOk = watchlistResult.status === 'fulfilled' && !watchlistResult.value.unavailable;
    const watchlist = watchlistResult.status === 'fulfilled' ? watchlistResult.value.items : [];
    const portfolioTickers = portfolioMembership(portfolioPositions);
    const watchlistTickers = new Set(watchlist.map((item) => normalizeTicker(item.symbol)));
    const mineAvailable = portfolioOk || watchlistOk;
    const minePartial = !portfolioOk || !watchlistOk;

    // Quick win UX 6: tesis > cartera > watchlist > resto; empate por ticker.
    // La pertenencia al bucket «tesis» sale de UNA query DISTINCT del backend
    // (/api/companies/thesis-tickers, misma semántica que latest_thesis del
    // snapshot). null = lectura fallida: el bucket degrada sin afirmar tesis.
    const thesisSet = thesisTickers === null ? null : new Set(thesisTickers.map(normalizeTicker));
    const hasThesis = (company: Company) => thesisSet?.has(normalizeTicker(company.ticker)) ?? false;
    const ordered = sortCompaniesByRelevance(companies, hasThesis, portfolioTickers, watchlistTickers);
    const relevanceByTicker = new Map(ordered.map((company, index) => [normalizeTicker(company.ticker), index]));

    // «Valorables» = tesis publicada + modelo publicable + valoración ok/partial.
    // Solo las empresas con tesis pueden serlo, así que se clasifican SUS
    // snapshots en lotes; el resto no necesita una llamada. Si la lista de
    // tesis no se pudo leer, el recuento se declara N/D y el filtro no afirma
    // que no haya valorables.
    const thesisCompanies = thesisSet ? ordered.filter((company) => thesisSet.has(normalizeTicker(company.ticker))) : [];
    const emptyClassification: Classification = { snapshots: {}, unreadable: new Set<string>(), pressure: null };
    let visiblePressure: SnapshotPressure | null = null;
    // Clasificación lean (sin conteos) salvo para ordenar por cobertura.
    const classifyMode = classificationMode(sort);
    const runClassification = (): Promise<Classification> =>
        visiblePressure
            ? Promise.resolve({ snapshots: {}, unreadable: new Set(thesisCompanies.map((c) => normalizeTicker(c.ticker))), pressure: visiblePressure })
            : thesisCompanies.length
            ? ssr.measure('snapshots-classify', async () => {
                  const classifyTickers = thesisCompanies.map((company) => company.ticker);
                  const { id: classifyUserId } = await requireAuthenticatedUser();
                  // Cache 60 s por usuario (lib/research/classification-cache.ts): contador/filtro «valorables».
                  return cachedClassification(classificationCacheScope(classifyUserId, classifyMode), classifyTickers.map(normalizeTicker), () => (classifyMode === 'lean' ? loadSnapshotsLean(classifyTickers) : loadSnapshots(classifyTickers)));
              })
            : Promise.resolve(emptyClassification);
    // Bloquea solo si el resultado visible depende de ella (scope valuable u orden por snapshot);
    // si no, el contador de «valorables» llega en su propio <Suspense>.
    const blocking = classificationBlocksRender(scope, sort);
    // null significa lectura fallida, no que ninguna empresa tenga tesis.
    // No se ordena, pagina ni cotiza un subconjunto que no se pudo construir.
    const rankingUnavailable = blocking && thesisSet === null;
    // Diferida: arranca DESPUÉS de los snapshots visibles (puerta), no en paralelo con ellos.
    const classifyGate = blocking ? null : afterGate(runClassification);
    const classificationPromise: Promise<Classification> = classifyGate ? classifyGate.promise : runClassification();
    // Evita un rechazo sin dueño si la página termina sin esperarla.
    classificationPromise.catch(() => undefined);
    const classification = blocking ? await classificationPromise : emptyClassification;
    const { valuableTickers, unreadableClassified } = blocking && thesisSet
        ? deriveValuable(thesisCompanies, classification)
        : { valuableTickers: new Set<string>(), unreadableClassified: 0 };
    const valuableAvailable = thesisSet !== null;
    const valuablePartial = !valuableAvailable || unreadableClassified > 0;

    const scopeContext = { portfolioTickers, watchlistTickers, valuableTickers };
    const allRows = ordered.map((company): CompanyRow => {
        const ticker = normalizeTicker(company.ticker);
        return buildRow(
            company,
            classification.snapshots[ticker] ?? null,
            classification.unreadable.has(ticker),
            thesisSet?.has(ticker) ?? false,
            relevanceByTicker.get(ticker) ?? 0,
        );
    });

    // F308: filtro, ámbito, orden y paginación en servidor. Solo la página
    // visible se materializa en el HTML.
    const scoped = filterResearchIndexScope(allRows, scope, scopeContext);
    const filtered = filterResearchIndex(scoped, query);
    const sorted = rankingUnavailable ? [] : sortResearchIndex(filtered, sort);
    const slice = paginateResearchIndex(sorted, requestedPage);

    // Snapshots de la página visible que no vinieron de la clasificación:
    // el lote visible se pide una vez; los fallos de la clasificación completa
    // pasan directamente al fallback. Las empresas sin tesis no necesitan
    // snapshot: su motivo ya es «Sin tesis publicada».
    const sliceTickers = slice.rows.map((row) => row.company.ticker);
    // Un solo lote de precios para las tarjetas visibles. Se lanza AQUÍ, antes
    // de esperar los snapshots de la página: depende solo de los tickers de la
    // página, no de los snapshots. Lanzado después (QA prod 2026-12-03) sumaba
    // sus ~7 s a la cascada (12,6 s + 7,3 s = 19,4 s de DOMContentLoaded). No
    // bloquea la cuadrícula: el <Suspense> pinta las tarjetas con el precio en
    // esqueleto (nunca un N/D que parezca dato ausente) y las repinta al llegar.
    // fetchDatedChanges traga sus errores: la promesa no rechaza sin dueño.
    // Frescura coherente con Explorar/Mercados: el cierre oficial del
    // viernes no es la única cifra un lunes con sesión en curso. La
    // cotización extendida del lote visible corre en paralelo y solo
    // sustituye al cierre si es de una sesión posterior (index-price);
    // con su propio tope para no comerse el presupuesto de precio (4 s)
    // ni tumbar el cierre datado si el lote extendido va lento.
    const datedPromise: Promise<DatedMap> = sliceTickers.length && !classification.pressure
        ? Promise.all([
              fetchDatedChanges(sliceTickers),
              Promise.race([
                  getExtendedQuotes(sliceTickers).catch(() => ({})),
                  new Promise<Record<string, never>>((resolve) => {
                      setTimeout(() => resolve({}), 3_500);
                  }),
              ]),
          ]).then(([dated, quotes]) => mergeIndexPrices(dated, quotes))
        : Promise.resolve({});
    const fullClassificationMisses = new Set<string>();
    const snapshotsToRead = sliceTickers.filter((ticker) => {
        const normalized = normalizeTicker(ticker);
        if (classifyMode === 'full' && classification.unreadable.has(normalized)) {
            fullClassificationMisses.add(normalized);
            return false;
        }
        return visibleNeedsFullSnapshot({
            mode: classifyMode,
            unreadable: classification.unreadable.has(normalized),
            classified: Boolean(classification.snapshots[normalized]),
            hasThesis: thesisSet === null ? null : thesisSet.has(normalized),
        });
    });
    let visible: SnapshotRead<CompanySnapshot>;
    try {
        visible = classification.pressure
            ? { snapshots: {}, unreadable: new Set(snapshotsToRead.map(normalizeTicker)), pressure: classification.pressure }
            : snapshotsToRead.length
            ? await ssr.measure('snapshots-visible', () => loadSnapshots(snapshotsToRead))
            : { snapshots: {}, unreadable: new Set<string>(), pressure: null };
        for (const ticker of fullClassificationMisses) visible.unreadable.add(ticker);
        visiblePressure = visible.pressure;
        if (!visiblePressure && visible.unreadable.size) {
            visible = await ssr.measure('snapshots-visible-fallback', () => recoverVisibleSnapshots(
                visible, sliceTickers, readVisibleSnapshotFallback,
            ));
            visiblePressure = visible.pressure;
        }
    } finally {
        // Abre la puerta aunque falle: el contador no puede quedar en esqueleto para siempre.
        classifyGate?.open();
    }
    const rows = slice.rows.map((row): CompanyRow => {
        const ticker = normalizeTicker(row.company.ticker);
        if (visible.unreadable.has(ticker)) {
            return buildRow(row.company, null, true, thesisSet?.has(ticker) ?? false, row.relevance);
        }
        const visibleSnapshot = visible.snapshots[ticker];
        if (visibleSnapshot) {
            return buildRow(row.company, visibleSnapshot, false, thesisSet?.has(ticker) ?? false, row.relevance);
        }
        return row;
    });

    const allCount = companies.length;
    const mineCount = filterResearchIndexScope(ordered, 'mine', scopeContext).length;
    const valuableCount = valuableAvailable && blocking ? valuableTickers.size : null;
    const deferValuableCount = valuableAvailable && !blocking;
    // Reintento de la nota parcial: misma vista; la clasificación degradada
    // no se cachea, así que volver a pedirla re-lee los lotes que faltaron.
    const scopeRetryHref = researchIndexHref(query, requestedPage, scope, sort);
    const scopeTabs: Array<{
        scope: ResearchIndexScope;
        label: string;
        count: number | null;
        partial: boolean;
    }> = [
        { scope: 'mine', label: t('research.scope.mine'), count: mineAvailable ? mineCount : null, partial: mineAvailable && minePartial },
        { scope: 'valuable', label: t('research.scope.valuable'), count: valuableCount, partial: valuablePartial && valuableAvailable },
        { scope: 'all', label: t('research.scope.all'), count: allCount, partial: false },
    ];

    const scopeEmpty = (() => {
        if (rankingUnavailable) {
            const isValuable = scope === 'valuable';
            return (
                <EmptyState
                    action={(
                        <>
                            <EmptyLink href={scopeRetryHref}>{t('common.actions.retry')}</EmptyLink>
                            <EmptyLink href={researchIndexHref(query, 1, isValuable ? 'all' : scope, 'relevance')}>
                                {t(isValuable ? 'research.scopeEmptyActionAll' : 'research.sort.relevance')}
                            </EmptyLink>
                        </>
                    )}
                    description={t(isValuable ? 'research.scopeValuableUnavailableDescription' : 'research.sortUnavailableDescription')}
                    icon={FileSearch}
                    title={t(isValuable ? 'research.scopeValuableUnavailableTitle' : 'research.sortUnavailableTitle')}
                />
            );
        }
        if (query) {
            return (
                <EmptyState
                    action={<EmptyLink href={researchIndexHref('', 1, scope, sort)}>{t('research.filterClearLong')}</EmptyLink>}
                    description={t('research.noMatchDescription')}
                    icon={FileSearch}
                    title={t('research.noMatchTitle', { query })}
                />
            );
        }
        if (scope === 'mine') {
            return (
                <EmptyState
                    action={
                        <div className="flex flex-wrap justify-center gap-3">
                            <EmptyLink href={researchIndexHref('', 1, 'all', sort)}>{t('research.scopeEmptyActionAll')}</EmptyLink>
                            <EmptyLink href="/watchlist">{t('research.emptyActionWatchlist')}</EmptyLink>
                        </div>
                    }
                    description={mineAvailable ? t('research.scopeMineDescription') : t('research.scopeMineUnavailableDescription')}
                    icon={FileSearch}
                    title={mineAvailable ? t('research.scopeMineTitle') : t('research.scopeMineUnavailableTitle')}
                />
            );
        }
        if (scope === 'valuable') {
            return (
                <EmptyState
                    action={<EmptyLink href={researchIndexHref('', 1, 'all', sort)}>{t('research.scopeEmptyActionAll')}</EmptyLink>}
                    description={valuableAvailable ? t('research.scopeValuableDescription') : t('research.scopeValuableUnavailableDescription')}
                    icon={FileSearch}
                    title={valuableAvailable ? t('research.scopeValuableTitle') : t('research.scopeValuableUnavailableTitle')}
                />
            );
        }
        return (
            <EmptyState
                action={<EmptyLink href="/search">{t('research.emptyActionSearch')}</EmptyLink>}
                description={t('research.emptyDescription')}
                icon={FileSearch}
                title={t('research.emptyTitle')}
            />
        );
    })();

    // Ámbito vacío sin búsqueda (0 en «Mis empresas»/«Valorables»): fuera
    // buscador, orden y «mostrando»; quedan pestañas y estado vacío con salida.
    const showControls = researchIndexShowsControls(scoped.length, query);

    // Este componente va dentro de <Suspense> (hace streaming tras el primer byte).
    const ssrLine = ssr.line('/research-contenido', null);
    if (ssrLine) console.info(ssrLine);
    if (deferValuableCount && thesisCompanies.length) {
        // La clasificación sigue en vuelo tras el primer byte: su duración se registra aparte.
        const settled = () => {
            const countLine = ssr.line('/research-conteo', null);
            if (countLine) console.info(countLine);
        };
        classificationPromise.then(settled, settled);
    }

    return (
        <>
            {ordered.length ? (
                <>
                    <nav aria-label={t('research.scopeAria')} className="mb-3 flex flex-wrap items-center gap-2 text-sm">
                        {scopeTabs.map((tab) => {
                            const active = tab.scope === scope;
                            const countText = tab.count === null ? fmt.na : `${fmt.formatNumber(tab.count)}${tab.partial ? '*' : ''}`;
                            return (
                                <Link prefetch={false}
                                    key={tab.scope}
                                    aria-current={active ? 'page' : undefined}
                                    className={`inline-flex min-h-[44px] items-center gap-2 rounded-full border px-3.5 py-1.5 text-sm transition-colors sm:min-h-0 ${
                                        active
                                            ? 'border-teal-500/50 bg-teal-500/10 font-medium text-teal-200 shadow-xs'
                                            : 'border-gray-700/70 bg-surface-1/60 text-gray-300 hover:border-gray-600 hover:text-gray-100'
                                    }`}
                                    href={researchIndexHref(query, 1, tab.scope, sort)}
                                    title={tab.partial ? t('research.scopePartial') : undefined}
                                >
                                    <span>{tab.label}</span>
                                    <LinkPendingIndicator />
                                    <span className={`text-xs ${active ? 'text-teal-200' : 'text-gray-500'}`}>
                                        {tab.scope === 'valuable' && deferValuableCount ? (
                                            <Suspense fallback={<span aria-label={t('research.scope.valuable')} className="inline-block h-3 w-6 animate-pulse rounded bg-gray-700/60 align-middle" />}>
                                                <ValuableCount classificationPromise={classificationPromise} fmt={fmt} mode="count" retryHref={scopeRetryHref} t={t} thesisCompanies={thesisCompanies} />
                                            </Suspense>
                                        ) : (
                                            countText
                                        )}
                                    </span>
                                </Link>
                            );
                        })}
                    </nav>
                    {blocking && valuableAvailable && unreadableClassified > 0 ? (
                        <ScopePartialNote
                            fmt={fmt}
                            read={thesisCompanies.length - unreadableClassified}
                            retryHref={scopeRetryHref}
                            t={t}
                            total={thesisCompanies.length}
                        />
                    ) : scopeTabs.some((tab) => tab.partial) ? (
                        <p className="mb-3 text-xs text-gray-500">{t('research.scopePartial')}</p>
                    ) : deferValuableCount ? (
                        <Suspense fallback={null}>
                            <ValuableCount classificationPromise={classificationPromise} fmt={fmt} mode="note" retryHref={scopeRetryHref} t={t} thesisCompanies={thesisCompanies} />
                        </Suspense>
                    ) : null}
                    {showControls ? (
                    <>
                    <form action="/research" className="mb-2 flex flex-wrap items-center gap-2" method="get" role="search" aria-label={t('research.filterLabel')}>
                        <label className="sr-only" htmlFor="research-index-q">
                            {t('research.filterLabel')}
                        </label>
                        {scope !== 'mine' ? <input name="scope" type="hidden" value={scope} /> : null}
                        {sort !== 'relevance' ? <input name="sort" type="hidden" value={sort} /> : null}
                        <TickerSearchInput
                            className="min-h-11 min-w-0 flex-1 rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 py-2 text-base text-gray-100 placeholder:text-gray-500 focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:max-w-xs sm:flex-none sm:text-sm"
                            defaultValue={query}
                            id="research-index-q"
                            name="q"
                            placeholder={t('research.filterLabel')}
                            options={ordered.map(company => ({symbol: company.ticker, name: company.name}))}
                        />
                        <button
                            className="min-h-[44px] rounded-lg border border-gray-700 px-3 py-2 text-sm font-medium bg-surface-1 text-gray-200 transition hover:border-teal-500/50 hover:bg-surface-2 sm:min-h-0"
                            type="submit"
                        >
                            {t('research.filterSubmit')}
                        </button>
                        {query ? (
                            <Link prefetch={false}
                                className="inline-flex min-h-11 items-center px-2 text-sm text-teal-300 hover:text-teal-200"
                                href={researchIndexHref('', 1, scope, sort)}
                            >
                                {t('research.filterClear')}
                            </Link>
                        ) : null}
                    </form>
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                    <nav aria-label={t('research.sortAria')} className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="text-gray-500">{t('research.sortLabel')}</span>
                        {SORT_OPTIONS.map((option) => {
                            const active = option.key === sort;
                            return (
                                <Link prefetch={false}
                                    key={option.key}
                                    aria-current={active ? 'page' : undefined}
                                    className={`inline-flex min-h-[44px] items-center rounded-full px-2.5 py-1 transition sm:min-h-0 ${
                                        active ? 'bg-teal-400/10 font-medium text-teal-300' : 'text-gray-400 hover:text-gray-200'
                                    }`}
                                    href={researchIndexHref(query, 1, scope, option.key)}
                                >
                                    {t(option.label)}
                                </Link>
                            );
                        })}
                    </nav>
                    {!rankingUnavailable ? (
                        <p className="text-xs text-gray-500">
                            {query
                                ? slice.total
                                    ? t('research.showingMatches', { from: fmt.formatNumber(slice.from), to: fmt.formatNumber(slice.to), total: fmt.formatNumber(slice.total), query, companies: fmt.formatNumber(ordered.length) })
                                    : t('research.zeroMatches', { query, companies: fmt.formatNumber(ordered.length) })
                                : t('research.showingAll', { from: fmt.formatNumber(slice.from), to: fmt.formatNumber(slice.to), total: fmt.formatNumber(slice.total) })}
                        </p>
                    ) : null}
                    </div>
                    </>
                    ) : null}
                    {visible.unreadable.size > 0 ? (
                        <p className="mb-3 text-xs text-gray-400">{t(visiblePressure ? 'research.visibleSnapshotsBusy' : 'research.visibleSnapshotsPartial')}</p>
                    ) : null}
                    {rows.length ? (
                        <Suspense fallback={<CompanyGrid dated={null} fmt={fmt} locale={locale} pricePending rows={rows} t={t} />}>
                            <PricedCompanyGrid datedPromise={datedPromise} fmt={fmt} locale={locale} rows={rows} t={t} />
                        </Suspense>
                    ) : (
                        scopeEmpty
                    )}
                    {slice.pages > 1 ? (
                        <nav aria-label={t('research.paginationAria')} className="mt-4 flex flex-wrap items-center gap-3 text-sm">
                            {slice.page > 1 ? (
                                <Link prefetch={false}
                                    className="inline-flex min-h-[44px] items-center rounded-lg border border-gray-700 px-3 py-1.5 text-gray-200 transition hover:border-teal-700 sm:min-h-0"
                                    href={researchIndexHref(query, slice.page - 1, scope, sort)}
                                >
                                    {t('research.previous')}
                                </Link>
                            ) : null}
                            {pageNumbers(slice.page, slice.pages).map((page, index, pages) => (
                                <span className="contents" key={page}>
                                    {index > 0 && page - pages[index - 1]! > 1 ? <span aria-hidden="true" className="px-1 text-gray-600">…</span> : null}
                                    {page === slice.page ? (
                                        <span aria-current="page" className="inline-flex min-h-[44px] min-w-11 items-center justify-center rounded-lg border border-teal-500/50 bg-teal-500/10 px-2 font-medium text-teal-200 sm:min-h-0">
                                            {fmt.formatNumber(page)}
                                        </span>
                                    ) : (
                                        <Link prefetch={false}
                                            className="inline-flex min-h-[44px] min-w-11 items-center justify-center rounded-lg border border-gray-700 px-2 py-1.5 text-gray-200 transition hover:border-teal-700 sm:min-h-0"
                                            href={researchIndexHref(query, page, scope, sort)}
                                        >
                                            {fmt.formatNumber(page)}
                                        </Link>
                                    )}
                                </span>
                            ))}
                            <span className="text-xs whitespace-nowrap text-gray-500">
                                {t('researchShared.pageOf', { current: fmt.formatNumber(slice.page), total: fmt.formatNumber(slice.pages) })}
                            </span>
                            {slice.page < slice.pages ? (
                                <Link prefetch={false}
                                    className="inline-flex min-h-[44px] items-center rounded-lg border border-gray-700 px-3 py-1.5 text-gray-200 transition hover:border-teal-700 sm:min-h-0"
                                    href={researchIndexHref(query, slice.page + 1, scope, sort)}
                                >
                                    {t('research.next')}
                                </Link>
                            ) : null}
                        </nav>
                    ) : null}
                </>
            ) : (
                <EmptyState
                    action={
                        <div className="flex flex-wrap justify-center gap-3">
                            <EmptyLink href="/search">{t('research.emptyActionSearch')}</EmptyLink>
                            <EmptyLink href="/watchlist">{t('research.emptyActionWatchlist')}</EmptyLink>
                        </div>
                    }
                    description={t('research.emptyDescription')}
                    icon={FileSearch}
                    title={t('research.emptyTitle')}
                />
            )}
        </>
    );
}

export default async function ResearchPage({
    searchParams,
}: {
    searchParams?: Promise<{ q?: string | string[]; page?: string | string[]; scope?: string | string[]; sort?: string | string[] }>;
}) {
    const t = await getT();
    const params = (await searchParams) ?? {};
    // Claves repetidas (?q=A&q=B) llegan como array: sin normalizar rompen la página.
    const query = firstSearchParam(params.q).trim();
    const requestedPage = parseIndexPage(firstSearchParam(params.page));
    const scope = parseResearchIndexScope(firstSearchParam(params.scope));
    const sort = parseResearchIndexSort(firstSearchParam(params.sort));

    // Una sola lectura del índice, detrás de Suspense: cabecera y Panel
    // pintan sin esperar al dashboard (LCP 3,6 s medido en prod a 390px,
    // 31-oct-2026).
    // Ancho de escritorio (W17): el tope max-w-7xl (1280 px) dejaba
    // ~300-500 px negros a la derecha a 1920 px. Por debajo de xl se
    // mantiene; a partir de xl el tope es 1600 px, el mismo que
    // `.container` y que el esqueleto de la ficha de research.
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
            <PageHeader
                actions={<WorkProductButton />}
                kicker={t('research.kicker')}
                title={t('research.indexTitle')}
            />

            {/* Índice del hub: Noticias, Recomendaciones, Cómo acertamos y
                Biblioteca, los hijos de Investigación del lateral. El
                enlace suelto a Biblioteca de la cabecera se retira: ya
                está aquí y en el lateral, no dos veces en la pantalla. */}
            <HubChildren hubHref="/research" />

            <Panel
                title={t('research.registryTitle')}
                description={t('research.coverageNote')}
            >
                {/* Clave por ámbito/orden/búsqueda/página: sin ella, al pulsar
                    «Valorables» o «Todas» React conservaba la lista anterior
                    hasta que el servidor resolvía (la clasificación bloquea
                    en «Valorables») y la pestaña parecía muerta. Con clave,
                    el esqueleto entra al instante y el ámbito cambia. */}
                <Suspense
                  key={`${scope}-${sort}-${query}-${requestedPage}`}
                  fallback={
                    <TimedFallback
                      description={t('ui.system.timedOutBody', { seconds: RESEARCH_INDEX_TIMEOUT_MS / 1000 })}
                      retryLabel={t('common.actions.retry')}
                      skeleton={<ResearchIndexSkeleton t={t} />}
                      timeoutMs={RESEARCH_INDEX_TIMEOUT_MS}
                      title={t('ui.system.timedOutTitle')}
                    />
                  }
                >
                    <ResearchIndexSection query={query} requestedPage={requestedPage} scope={scope} sort={sort} />
                </Suspense>
            </Panel>
        </main>
    );
}
