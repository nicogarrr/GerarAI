import type { Metadata } from 'next';
import Link from 'next/link';
import { unstable_rethrow } from 'next/navigation';
import { Suspense } from 'react';
import { ExternalLink, FileText } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { EmptyState } from '@/components/ui/empty-state';
import BackendOffline from '@/components/system/BackendOffline';
import { OverflowScrollRegion } from '@/components/ui/overflow-scroll-region';
import { SyncPortfoliosButton } from '../inversores/_components/SyncPortfoliosButton';
import {
    getManagerChanges,
    getManagerHoldings,
    getOwnershipManagers,
    type ManagerChanges,
    type ManagerHoldings,
} from '@/lib/actions/ownership.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { form13fValueToUsd } from '@/lib/form13f-value';
import type { Formatters } from '@/lib/format';
import { getFormat, getT } from '@/lib/i18n/server';
import type { TranslateFn } from '@/lib/i18n/translate';

type TranslationKey = Parameters<TranslateFn>[0];

import SyncButton from './SyncButton';
import { MostBought } from './_components/MostBought';
import { Overlap } from './_components/Overlap';
import { holdingClassLabel, holdingsVerificationNote, holdingTypeLabel, ownershipManagerName } from '@/lib/ownership-display';
import { ownershipLimitations, ownershipNote } from '@/lib/research/ownership-display';

const CHANGE_LABELS = {
    new: 'ownership.page.change.new',
    closed: 'ownership.page.change.closed',
    increased: 'ownership.page.change.increased',
    decreased: 'ownership.page.change.decreased',
    unchanged: 'ownership.page.change.unchanged',
    unknown: 'ownership.page.change.unknown',
} as const satisfies Record<string, TranslationKey>;
const isChangeKey = (value: string): value is keyof typeof CHANGE_LABELS => Object.hasOwn(CHANGE_LABELS, value);

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return { title: t('ownership.page.metaTitle'), description: t('ownership.page.metaDescription') };
}

/** El <value> del 13F va en dolares desde 2023 y en miles antes: se normaliza por
 *  la fecha del informe y se muestra el importe en USD. */
function formatValueUsd(raw: number | null, reportDate: string | null | undefined, fmt: Formatters): string {
    const dollars = form13fValueToUsd(raw, reportDate);
    return dollars === null ? fmt.na : fmt.formatMarketCapUsd(dollars);
}

function formatShares(shares: number | null, fmt: Formatters): string {
    if (shares === null) return fmt.na;
    return fmt.formatNumber(shares, { maximumFractionDigits: 0 });
}

/** Periodo 13F ("2026-06-30"): fecha en español; si el backend manda una
 *  etiqueta de trimestre, se muestra tal cual en vez de esconderla. */
function reportLabel(value: string | null | undefined, fmt: Formatters): string {
    return value ? fmt.formatDate(value, { day: 'numeric', month: 'short', year: 'numeric' }, value) : fmt.na;
}

type PageProps = {
    searchParams: Promise<{ cik?: string; vista?: string; pagina?: string; compras?: string; filas?: string; cambios?: string }>;
};

// Vistas de Movimientos 13F: el mismo dataset (SEC 13F, EDGAR) en tres cortes.
// Antes eran páginas sueltas del hub Inversores (decisión de Nico, 2026-10-20).
const VIEWS = [
    ['gestor', 'ownership.page.views.gestor'],
    ['mas-compradas', 'ownership.page.views.masCompradas'],
    ['solape', 'ownership.page.views.solape'],
] as const satisfies readonly (readonly [string, TranslationKey])[];
type View = (typeof VIEWS)[number][0];

/**
 * Tope inicial de filas del 13F de un gestor. Dimensionado con el mayor real
 * de la lista curada: Bridgewater declaró 974 posiciones en 2026-Q3 (Soros,
 * el segundo, ~230); el resto son carteras concentradas muy por debajo. 100
 * cubre enteras a casi todos y acota el DOM inicial de un 13F gigante;
 * `?filas=todas` muestra el informe completo tal como se declaró.
 */
const HOLDINGS_INITIAL_CAP = 100;

/** Mismo criterio para la tabla de movimientos: un trimestre activo de un
    13F gigante puede traer cientos de cambios. Parámetro independiente
    (`?cambios=todos`): expandir una tabla no debe expandir la otra. */
const CHANGES_INITIAL_CAP = 100;

/** Variación absoluta de valor declarado de un movimiento 13F. Ambos valores
    nulos = variación desconocida (-1): cae por debajo de un cero real, igual
    que los nulos de posiciones. Un lado nulo cuenta 0 (una salida con valor
    anterior conocido sí mide). */
function changeValueDelta(row: ManagerChanges['changes'][number]): number {
    if (row.value_usd_thousands_latest == null && row.value_usd_thousands_previous == null) return -1;
    return Math.abs((row.value_usd_thousands_latest ?? 0) - (row.value_usd_thousands_previous ?? 0));
}


export default async function OwnershipPage({ searchParams }: PageProps) {
    const { cik: selectedCik, vista, pagina, compras, filas, cambios } = await searchParams;
    const t = await getT();
    const fmt = await getFormat();
    const NA = fmt.na;
    const view: View = vista === 'mas-compradas' || vista === 'solape' ? vista : 'gestor';
    const activeHref = view === 'gestor'
        ? selectedCik
            ? `/ownership?cik=${encodeURIComponent(selectedCik)}`
            : '/ownership'
        : `/ownership?vista=${view}`;
    // La lista de gestores es la lectura esencial: sin ella la página no tiene
    // nada que mostrar. Antes su fallo se tragaba con `.catch(() => null)` y la
    // pantalla decía "no hay gestores (o el backend no responde)": dos estados
    // en un mismo texto, imposible de distinguir para el usuario.
    let managers: Awaited<ReturnType<typeof getOwnershipManagers>>['managers'] = [];
    let limitations: Awaited<ReturnType<typeof getOwnershipManagers>>['limitations'] = [];
    if (view === 'gestor') {
        try {
            const managersResult = await getOwnershipManagers();
            managers = managersResult.managers;
            limitations = managersResult.limitations;
        } catch (error) {
            if (isBackendUnavailableError(error)) {
                return <BackendOffline feature={t('ownership.page.feature')} retryHref={activeHref} />;
            }
            throw error;
        }
    }
    const activeCik = selectedCik ?? managers[0]?.cik ?? null;

    let holdings: ManagerHoldings | null = null;
    let changes: ManagerChanges | null = null;
    let managerReadFailed = false;
    let holdingsCapped = false;
    let visibleHoldingsRows: ManagerHoldings['holdings'] = [];
    let changesCapped = false;
    let visibleChangeRows: ManagerChanges['changes'] = [];
    if (view === 'gestor' && activeCik) {
        const [holdingsRead, changesRead] = await Promise.allSettled([
            getManagerHoldings(activeCik),
            getManagerChanges(activeCik),
        ]);
        const readErrors = [holdingsRead, changesRead].flatMap((read) =>
            read.status === 'rejected' ? [read.reason] : [],
        );
        for (const error of readErrors) unstable_rethrow(error);
        managerReadFailed = readErrors.length > 0;
        holdings = holdingsRead.status === 'fulfilled' ? holdingsRead.value : null;
        changes = changesRead.status === 'fulfilled' ? changesRead.value : null;

        // El informe llega «tal como se declaró» (sin orden garantizado): la
        // vista acotada muestra las mayores por valor declarado (nulos al
        // final); la completa (?filas=todas) conserva el orden del filing.
        if (holdings) {
            const allRows = holdings.holdings;
            holdingsCapped = filas !== 'todas' && allRows.length > HOLDINGS_INITIAL_CAP;
            visibleHoldingsRows = holdingsCapped
                ? [...allRows]
                      .sort((a, b) => (b.value_usd_thousands ?? -1) - (a.value_usd_thousands ?? -1))
                      .slice(0, HOLDINGS_INITIAL_CAP)
                : allRows;
        }
        if (changes) {
            // La tabla ya excluye «sin cambio»; el cap ordena por variación
            // absoluta de valor declarado (desconocidas al final, estables).
            const moves = changes.changes.filter((c) => c.change !== 'unchanged');
            changesCapped = cambios !== 'todos' && moves.length > CHANGES_INITIAL_CAP;
            visibleChangeRows = changesCapped
                ? [...moves]
                      .sort((a, b) => changeValueDelta(b) - changeValueDelta(a))
                      .slice(0, CHANGES_INITIAL_CAP)
                : moves;
        }
        // Mismo backend para las tres lecturas: si alguna cae, el 13F entero no
        // es fiable y se dice, en vez de pintar tablas a medias como vacías.
        if (readErrors.some(isBackendUnavailableError)) {
            return <BackendOffline feature={t('ownership.page.feature')} retryHref={activeHref} />;
        }
    }

    const allLimitations = [...new Set([...limitations, ...(changes?.limitations ?? [])])];

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6 overflow-x-clip">
            <header className="flex items-center justify-between gap-3 border-b border-gray-800 pb-4">
                <h1 className="text-xl font-bold text-gray-100 sm:text-2xl">{t('ownership.page.title')}</h1>
                <SyncButton />
            </header>

            <nav aria-label={t('ownership.page.viewsAria')} className="flex flex-nowrap gap-2 overflow-x-auto scroll-affordance-x">
                {VIEWS.map(([id, labelKey]) => (
                    <Link
                        aria-current={view === id ? 'page' : undefined}
                        className={`inline-flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-lg px-3 py-2 text-sm transition-colors md:min-h-0 ${view === id ? 'bg-teal-400/10 text-teal-300' : 'text-gray-400 hover:bg-gray-900 hover:text-gray-100'}`}
                        href={id === 'gestor' ? '/ownership' : `/ownership?vista=${id}`}
                        key={id}
                    >
                        {t(labelKey)}
                    </Link>
                ))}
            </nav>

            {view === 'mas-compradas' ? (
                <Suspense fallback={<div className="h-48 animate-pulse rounded-2xl border border-gray-800 bg-surface-1" aria-hidden="true" />}>
                    <MostBought pagina={pagina} />
                </Suspense>
            ) : null}
            {view === 'solape' ? (
                <Suspense fallback={<div className="h-48 animate-pulse rounded-2xl border border-gray-800 bg-surface-1" aria-hidden="true" />}>
                    <Overlap compras={compras} pagina={pagina} />
                </Suspense>
            ) : null}

            {view !== 'gestor' ? null : !managers.length ? (
                <EmptyState
                    title={t('ownership.page.noManagers')}
                />
            ) : (
                <section className="flex flex-nowrap gap-2 overflow-x-auto scroll-affordance-x">
                    {managers.map((manager) => (
                        <Link
                            className={`max-w-full rounded-lg border px-3 py-2 text-sm ${manager.cik === activeCik ? 'border-teal-700 bg-teal-950/30 text-teal-200' : 'border-gray-800 bg-surface-1 text-gray-300 hover:border-gray-700'}`}
                            href={`/ownership?cik=${manager.cik}`}
                            key={manager.cik}
                            scroll={false}
                        >
                            {ownershipManagerName(manager.cik, manager.name)}
                        </Link>
                    ))}
                </section>
            )}

            {managerReadFailed ? (
                <section role="alert" className="rounded-xl border border-gray-800 bg-surface-1 p-5 text-sm text-gray-400">
                    <h2 className="font-semibold text-gray-100">{t('ui.dataState.errorTitle')}</h2>
                    <Link className="mt-2 inline-flex min-h-11 items-center text-teal-300" href={activeHref}>
                        {t('common.actions.retry')}
                    </Link>
                </section>
            ) : null}
            {view === 'gestor' && activeCik && holdings ? (
                holdings.status !== 'unavailable' ? (
                    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
                        <div className="flex flex-col gap-2 md:flex-row md:items-center">
                            <h2 className="font-semibold text-gray-100">
                                {ownershipManagerName(activeCik, holdings.manager ?? activeCik)} - {t('ownership.page.report', { date: reportLabel(holdings.report_date, fmt) })}
                                <span className="ml-2 text-xs font-normal text-gray-500">{t('ownership.page.publishedLag')}</span>
                            </h2>
                            <Badge className="md:ml-auto" variant="outline">
                                {t('ownership.page.coverage', { value: holdings.coverage ?? NA })}
                            </Badge>
                        </div>
                        {holdingsVerificationNote(holdings.status, fmt.locale) ? (
                            <p className="mt-2 text-sm text-gray-400">{holdingsVerificationNote(holdings.status, fmt.locale)}</p>
                        ) : null}
                        {/* Una sola tabla responsiva (decisión de diseño, 2026-11-14): fila
                            tarjeta debajo de md, fila de tabla desde md; mismo contenido en
                            ambos viewports, una participación = una fila. */}
                        <OverflowScrollRegion label={t('ownership.page.holdingsAria')} className="mt-4">
                            <table className="block w-full text-left text-sm md:table md:min-w-[820px] [&_th]:md:px-2 [&_td]:md:px-2 [&_th:first-child]:md:pl-0 [&_td:first-child]:md:pl-0 [&_th:last-child]:md:pr-0 [&_td:last-child]:md:pr-0">
                                <caption className="sr-only">{t('ownership.page.holdingsCaption')}</caption>
                                <thead className="hidden text-xs uppercase text-gray-500 md:table-header-group">
                                    <tr>
                                        <th className="border-b border-gray-800 py-2" scope="col">{t('ownership.page.col.issuerDeclared')}</th>
                                        <th className="border-b border-gray-800 py-2" scope="col">{t('ownership.page.col.class')}</th>
                                        <th className="border-b border-gray-800 py-2" scope="col">CUSIP</th>
                                        <th className="border-b border-gray-800 py-2 text-right" scope="col">{t('ownership.page.col.value')}</th>
                                        <th className="border-b border-gray-800 py-2 text-right" scope="col">{t('ownership.page.col.shares')}</th>
                                        <th className="border-b border-gray-800 py-2" scope="col">{t('ownership.page.col.type')}</th>
                                        <th className="border-b border-gray-800 py-2" scope="col">{t('ownership.page.col.filing')}</th>
                                    </tr>
                                </thead>
                                <tbody className="block space-y-3 md:table-row-group md:space-y-0">
                                    {visibleHoldingsRows.map((row) => (
                                        <tr aria-label={row.name_of_issuer ?? NA} className="block rounded-lg border border-gray-800 p-3 [overflow-wrap:anywhere] md:table-row md:rounded-none md:border-0 md:border-b md:border-gray-900 md:p-0" key={`${row.accession_number}-${row.cusip}-${row.title_of_class}-${row.put_call ?? ''}`}>
                                            <th className="block py-0 text-left text-sm font-normal text-gray-200 md:table-cell md:py-3" scope="row">
                                                {row.name_of_issuer ?? NA}
                                                {row.is_amendment ? (
                                                    <Badge className="ml-2" variant="outline">{t('ownership.page.amendment')}</Badge>
                                                ) : null}
                                            </th>
                                            <td className="block text-gray-400 md:table-cell md:py-3"><span className="block text-xs text-gray-400 md:hidden">{t('ownership.page.col.class')}</span>{holdingClassLabel(row.title_of_class, fmt.locale) ?? NA}</td>
                                            <td className="block whitespace-nowrap font-mono text-xs text-gray-400 md:table-cell md:py-3"><span className="block text-xs text-gray-400 md:hidden">CUSIP</span>{row.cusip ?? NA}</td>
                                            <td className="block whitespace-nowrap tabular-nums text-gray-200 md:table-cell md:py-3 md:text-right"><span className="block text-xs font-normal text-gray-400 tabular-nums md:hidden">{t('ownership.page.col.value')}</span>{formatValueUsd(row.value_usd_thousands, holdings.report_date, fmt)}</td>
                                            <td className="block whitespace-nowrap tabular-nums text-gray-400 md:table-cell md:py-3 md:text-right"><span className="block text-xs font-normal text-gray-400 tabular-nums md:hidden">{t('ownership.page.col.shares')}</span>{formatShares(row.shares, fmt)}</td>
                                            <td className="block whitespace-nowrap text-gray-400 md:table-cell md:py-3"><span className="block text-xs text-gray-400 md:hidden">{t('ownership.page.col.type')}</span>{holdingTypeLabel(row.put_call, row.share_type, fmt.locale) ?? NA}</td>
                                            <td className="block whitespace-nowrap md:table-cell md:py-3">
                                                <span className="block text-xs text-gray-400 md:hidden">{t('ownership.page.col.filing')}</span>
                                                {row.filing_url ? (
                                                    <a
                                                        className="inline-flex min-h-11 items-center gap-1 text-teal-300 hover:text-teal-200"
                                                        href={row.filing_url}
                                                        rel="noreferrer"
                                                        target="_blank"
                                                    >
                                                        <FileText aria-hidden="true" className="h-3.5 w-3.5" />
                                                        XML
                                                        <ExternalLink aria-hidden="true" className="h-3 w-3" />
                                                    </a>
                                                ) : (
                                                    NA
                                                )}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </OverflowScrollRegion>
                        {holdingsCapped ? (
                            <p className="mt-3 text-sm text-gray-400">
                                {t('ownership.page.holdingsCappedNote', { shown: fmt.formatNumber(visibleHoldingsRows.length, { maximumFractionDigits: 0 }), total: fmt.formatNumber(holdings.holdings.length, { maximumFractionDigits: 0 }) })}{' '}
                                <Link className="text-teal-300 hover:text-teal-200" href={`/ownership?cik=${encodeURIComponent(activeCik)}&filas=todas${cambios === 'todos' ? '&cambios=todos' : ''}`}>
                                    {t('ownership.page.showAllHoldings', { total: fmt.formatNumber(holdings.holdings.length, { maximumFractionDigits: 0 }) })}
                                </Link>
                            </p>
                        ) : null}
                        {!holdingsCapped && holdings.holdings.length > HOLDINGS_INITIAL_CAP ? (
                            <p className="mt-3 text-sm text-gray-400">
                                <Link className="text-teal-300 hover:text-teal-200" href={`/ownership?cik=${encodeURIComponent(activeCik)}${cambios === 'todos' ? '&cambios=todos' : ''}`}>
                                    {t('ownership.page.showCappedHoldings', { cap: fmt.formatNumber(HOLDINGS_INITIAL_CAP, { maximumFractionDigits: 0 }) })}
                                </Link>
                            </p>
                        ) : null}
                        {/* fetched_at puede ser null (sin fecha real de descarga el backend
                            la declara nula, no fabrica una): sin fecha no se pinta etiqueta,
                            nunca un «N/D» que sugiere descarga sin datar. */}
                        {holdings.provenance?.fetched_at ? (
                            <p className="mt-3 text-xs text-gray-500">
                                {t('ownership.page.fetchedAt', { datetime: fmt.formatUserDateTime(holdings.provenance.fetched_at) })}
                            </p>
                        ) : null}
                    </section>
                ) : (
                    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5 text-sm text-gray-400">
                        <h2 className="font-semibold text-gray-100">{t('ownership.page.noData')}</h2>
                        <p className="mt-2">{t('ownership.page.noDataHint')}</p>
                        <SyncPortfoliosButton label={t('ownership.page.sync')} queuedText={t('ownership.page.syncQueued')} />
                    </section>
                )
            ) : null}
            {view === 'gestor' && activeCik && changes ? (
                changes.status === 'ok' ? (
                    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
                        <div className="flex flex-col gap-2 md:flex-row md:items-center">
                            <h2 className="font-semibold text-gray-100">
                                {t('ownership.page.changesTitle', { from: reportLabel(changes.previous_report, fmt), to: reportLabel(changes.latest_report, fmt) })}
                                <span className="ml-2 text-xs font-normal text-gray-500">{t('ownership.page.changesLag')}</span>
                            </h2>
                            <Badge className="md:ml-auto" variant="outline">
                                {t('ownership.page.moves', { n: fmt.formatNumber(changes.changes.filter((c) => c.change !== 'unchanged' && c.change !== 'unknown').length, { maximumFractionDigits: 0 }) })}
                            </Badge>
                        </div>
                        <p className="mt-2 text-xs text-gray-500">{changes.compared_accessions?.rule}</p>
                        {/* Una sola tabla responsiva (decisión de diseño, 2026-11-14), mismo
                            patrón que participaciones: un movimiento = una fila. */}
                        <OverflowScrollRegion label={t('ownership.page.changesAria')} className="mt-4">
                            <table className="block w-full text-left text-sm md:table md:min-w-[720px]">
                                <caption className="sr-only">{t('ownership.page.changesCaption')}</caption>
                                <thead className="hidden text-xs uppercase text-gray-500 md:table-header-group">
                                    <tr>
                                        <th className="border-b border-gray-800 py-2" scope="col">{t('ownership.page.col.issuer')}</th>
                                        <th className="border-b border-gray-800 py-2" scope="col">CUSIP</th>
                                        <th className="border-b border-gray-800 py-2" scope="col">{t('ownership.page.col.change')}</th>
                                        <th className="border-b border-gray-800 py-2 text-right" scope="col">{t('ownership.page.col.sharesBefore')}</th>
                                        <th className="border-b border-gray-800 py-2 text-right" scope="col">{t('ownership.page.col.sharesNow')}</th>
                                        <th className="border-b border-gray-800 py-2 text-right" scope="col">{t('ownership.page.col.valueBefore')}</th>
                                        <th className="border-b border-gray-800 py-2 text-right" scope="col">{t('ownership.page.col.valueNow')}</th>
                                    </tr>
                                </thead>
                                <tbody className="block space-y-3 md:table-row-group md:space-y-0">
                                    {visibleChangeRows.map((row) => (
                                        <tr aria-label={row.name_of_issuer ?? NA} className="block rounded-lg border border-gray-800 p-3 [overflow-wrap:anywhere] md:table-row md:rounded-none md:border-0 md:border-b md:border-gray-900 md:p-0" key={`${row.cusip}-${row.title_of_class}-${row.put_call ?? ''}`}>
                                            <th className="block py-0 text-left text-sm font-normal text-gray-200 md:table-cell md:py-3" scope="row">{row.name_of_issuer ?? NA}</th>
                                            <td className="block whitespace-nowrap font-mono text-xs text-gray-400 md:table-cell md:py-3"><span className="block text-xs text-gray-400 md:hidden">CUSIP</span>{row.cusip ?? NA}</td>
                                            <td className="block md:table-cell md:py-3">
                                                <span className="block text-xs text-gray-400 md:hidden">{t('ownership.page.col.change')}</span>
                                                <Badge variant="outline">{isChangeKey(row.change) ? t(CHANGE_LABELS[row.change]) : row.change}</Badge>
                                                {row.notice ? <p className="mt-1 text-xs text-gray-500/90">{ownershipNote(row.notice, fmt.locale)}</p> : null}
                                            </td>
                                            <td className="block whitespace-nowrap tabular-nums text-gray-400 md:table-cell md:py-3 md:text-right"><span className="block text-xs font-normal text-gray-400 tabular-nums md:hidden">{t('ownership.page.col.sharesBefore')}</span>{formatShares(row.shares_previous, fmt)}</td>
                                            <td className="block whitespace-nowrap tabular-nums text-gray-200 md:table-cell md:py-3 md:text-right"><span className="block text-xs font-normal text-gray-400 tabular-nums md:hidden">{t('ownership.page.col.sharesNow')}</span>{formatShares(row.shares_latest, fmt)}</td>
                                            <td className="block whitespace-nowrap tabular-nums text-gray-400 md:table-cell md:py-3 md:text-right"><span className="block text-xs font-normal text-gray-400 tabular-nums md:hidden">{t('ownership.page.col.valueBefore')}</span>{formatValueUsd(row.value_usd_thousands_previous, changes.previous_report, fmt)}</td>
                                            <td className="block whitespace-nowrap tabular-nums text-gray-200 md:table-cell md:py-3 md:text-right"><span className="block text-xs font-normal text-gray-400 tabular-nums md:hidden">{t('ownership.page.col.valueNow')}</span>{formatValueUsd(row.value_usd_thousands_latest, changes.latest_report, fmt)}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </OverflowScrollRegion>
                        {changesCapped ? (
                            <p className="mt-3 text-sm text-gray-400">
                                {t('ownership.page.changesCappedNote', { shown: fmt.formatNumber(visibleChangeRows.length, { maximumFractionDigits: 0 }), total: fmt.formatNumber(changes.changes.filter((c) => c.change !== 'unchanged').length, { maximumFractionDigits: 0 }) })}{' '}
                                <Link className="text-teal-300 hover:text-teal-200" href={`/ownership?cik=${encodeURIComponent(activeCik)}${filas === 'todas' ? '&filas=todas' : ''}&cambios=todos`}>
                                    {t('ownership.page.showAllChanges', { total: fmt.formatNumber(changes.changes.filter((c) => c.change !== 'unchanged').length, { maximumFractionDigits: 0 }) })}
                                </Link>
                            </p>
                        ) : null}
                        {!changesCapped && changes.changes.filter((c) => c.change !== 'unchanged').length > CHANGES_INITIAL_CAP ? (
                            <p className="mt-3 text-sm text-gray-400">
                                <Link className="text-teal-300 hover:text-teal-200" href={`/ownership?cik=${encodeURIComponent(activeCik)}${filas === 'todas' ? '&filas=todas' : ''}`}>
                                    {t('ownership.page.showCappedChanges', { cap: fmt.formatNumber(CHANGES_INITIAL_CAP, { maximumFractionDigits: 0 }) })}
                                </Link>
                            </p>
                        ) : null}
                        {changes.changes.every((c) => c.change === 'unchanged') ? (
                            <p className="mt-3 text-sm text-gray-400">{t('ownership.page.noMoves')}</p>
                        ) : null}
                    </section>
                ) : (
                    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5 text-sm text-gray-400">
                        <h2 className="font-semibold text-gray-100">{t('ownership.page.changesUnavailable')}</h2>
                        <p className="mt-2">
                            {changes.status === 'insufficient_history'
                                ? t('ownership.page.needTwoReports')
                                : t('ownership.page.syncToCompare')}
                        </p>
                    </section>
                )
            ) : null}
            {allLimitations.length ? (
                <details className="rounded-lg border border-gray-800 bg-surface-1 px-4 py-3 text-sm text-gray-500">
                    <summary className="min-h-11 cursor-pointer select-none py-3 text-xs font-medium text-gray-400 hover:text-gray-300">
                        {t('ownership.page.limits')}
                    </summary>
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5">
                        {allLimitations.map((item) => <li key={item}>{ownershipLimitations(item, fmt.locale, NA)}</li>)}
                    </ul>
                </details>
            ) : null}
        </main>
    );
}
