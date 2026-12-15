'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Pager } from '@/components/research/Pager';
import { InfoTip } from '@/components/ui/info-tip';
import { useRouter } from 'next/navigation';
import { ExternalLink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { isValidCurrencyCode } from '@/lib/format';
import { useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import type { Formatters } from '@/lib/format';
import type { InsiderFeedResult, InsiderFeedSignal, InsiderFeedTransaction } from '@/lib/actions/insider.actions';
import { insiderName, insiderRole, isInstitutionalInsiderName, issuerDisplayName, sideLabel } from '@/lib/insider/format';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

// La divisa es por operacion y siempre declarada (SEC = USD, PDMR UK = GBP);
// nunca se asume una ni se mezclan en un solo formato.
const usd = (f: Formatters, value: number | null | undefined, digits = 0, currency?: string) =>
    typeof value === 'number' && Number.isFinite(value)
        ? currency
            ? f.formatPrice(value, currency, { minimumFractionDigits: digits, maximumFractionDigits: digits })
            : f.formatNumber(value, { minimumFractionDigits: digits, maximumFractionDigits: digits })
        : '—';
// El backend declara la divisa por operacion (SEC Form 4 = USD; PDMR UK = la
// que informe la fuente: GBP/USD/EUR... y 93/307 llegan sin informar). Si
// falta: numero sin simbolo + "divisa no informada", nunca se asume.
const txCurrency = (tx: InsiderFeedTransaction) => (tx.currency && isValidCurrencyCode(tx.currency) ? tx.currency : undefined);

function href(side: string, days: number) {
    const params = new URLSearchParams();
    if (side !== 'all') params.set('lado', side);
    if (days !== 90) params.set('dias', String(days));
    const query = params.toString();
    return query ? `/insider?${query}` : '/insider';
}

function Filter<T extends string | number>({
    options,
    current,
    build,
    label,
}: {
    options: readonly (readonly [T, string])[];
    current: T;
    build: (value: T) => string;
    label: string;
}) {
    return (
        <nav aria-label={label} className="flex gap-1">
            {options.map(([value, text]) => (
                <Link
                    aria-current={value === current ? 'page' : undefined}
                    className={`inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-medium ${value === current ? 'bg-teal-400/10 text-teal-300' : 'text-gray-400 hover:bg-gray-800 hover:text-gray-100'}`}
                    href={build(value)}
                    key={String(value)}
                >
                    {text}
                </Link>
            ))}
        </nav>
    );
}

/**
 * Importe de una señal. Si falta el importe de alguna compra de la ventana,
 * total_value llega null y se muestra el mínimo conocido con su aviso —nunca
 * una suma parcial como si fuera el total—; sin ningún dato, N/D.
 */
function signalAmountText(t: TFunction, f: Formatters, signal: InsiderFeedSignal): string {
    const total = signal.value ?? signal.total_value;
    if (typeof total === 'number' && Number.isFinite(total)) return usd(f, total, 0, 'USD');
    const known = signal.known_total_value;
    const missing = signal.window_value_missing;
    if (typeof known === 'number' && Number.isFinite(known) && typeof missing === 'number' && missing > 0) {
        return t('insider.feed.amountMinKnown', { known: usd(f, known, 0, 'USD'), missing: f.formatNumber(missing, { maximumFractionDigits: 0 }) });
    }
    return t('insider.feed.amountNa');
}

/** Fila de señal (cluster / CEO-CFO / gran compra): ticker, quién, cuánto y cuándo. */
function SignalLine({ signal, children }: { signal: InsiderFeedSignal; children?: React.ReactNode }) {
    const t = useT();
    const f = useFormat();
    return (
        <li className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
            <Link className="inline-flex min-h-11 min-w-11 items-center font-semibold text-teal-300 hover:text-teal-200" href={`/insider?ticker=${signal.ticker}`}>
                {signal.ticker}
            </Link>
            {issuerDisplayName(signal.ticker, signal.issuer_name) ? <span className="text-gray-400">{issuerDisplayName(signal.ticker, signal.issuer_name)}</span> : null}
            {signal.insider ? <span className="text-gray-100">{insiderName(signal.insider)}</span> : null}
            {signal.role || signal.officer_title ? (
                <span className="text-gray-400">{insiderRole(signal.role, signal.officer_title, f.locale)}</span>
            ) : null}
            {isInstitutionalInsiderName(signal.insider) ? (
                <span className="rounded-full bg-indigo-950/60 px-2 py-0.5 text-xs font-semibold text-indigo-300">{t('insider.feed.institutional')}</span>
            ) : null}
            {children}
            <span className="tabular-nums text-gray-300">{signalAmountText(t, f, signal)}</span>
            <span className="text-gray-500">{signal.window_start && signal.date && signal.window_start.slice(0, 10) !== signal.date.slice(0, 10)
                ? t('insider.feed.clusterRange', { from: f.formatDate(signal.window_start), to: f.formatDate(signal.date) })
                : signal.date ? f.formatDate(signal.date) : signal.window_start ? t('insider.feed.sinceDate', { date: f.formatDate(signal.window_start) }) : '—'}</span>
        </li>
    );
}

function trancheNote(t: TFunction, f: Formatters, tranches: number | undefined): string | null {
    return tranches && tranches > 1 ? t('insider.feed.trancheNote', { n: f.formatNumber(tranches, { maximumFractionDigits: 0 }) }) : null;
}

const FEED_PAGE_SIZE = 25;

/** Fila exacta repetida es el mismo dato dos veces —p. ej. REPX duplicado—,
 *  no dos operaciones: se pinta una. La clave es lo VISIBLE (ticker, insider,
 *  cargo, lado, fecha, acciones, precio, importe, divisa, formulario, tramos
 *  y plan), SIN accession_number: la misma operación re-presentada bajo otro
 *  accession se veía dos veces idéntica pese al aviso de deduplicación,
 *  porque la clave anterior incluía el accession. Tramos distintos ya vienen
 *  agregados por el backend en una fila; si difieren en algo visible, la
 *  clave difiere y se conservan. */
const visibleName = (name: string | null | undefined) => insiderName(name)
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

export function dedupeFeedTransactions(transactions: InsiderFeedTransaction[]): InsiderFeedTransaction[] {
    const seen = new Set<string>();
    return transactions.filter((tx) => {
        const key = [
            tx.ticker?.trim().toUpperCase() ?? '', visibleName(tx.insider),
            // Cargo VISIBLE: role y officer_title son dos campos para el mismo
            // texto; exigir ambos dejaba pasar copias idénticas en pantalla.
            (tx.officer_title || tx.role || '').trim().toLowerCase(), tx.side ?? '', (tx.date ?? '').slice(0, 10),
            tx.shares ?? '', tx.price ?? '', tx.value ?? '', tx.currency ?? '',
            // 4 y 4/A son la misma operación (enmienda); PDMR/CA sí se distinguen.
            tx.form === 'PDMR' || tx.form === 'CA-INSIDER' ? tx.form : 'SEC', tx.tranches ?? '', tx.rule_10b5_1 ? '10b5-1' : '',
        ].join('|');
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

function signalKey(signal: InsiderFeedSignal): string {
    return [
        signal.ticker?.trim().toUpperCase() ?? '', visibleName(signal.insider),
        (signal.officer_title || signal.role || '').trim().toLowerCase(), signal.value ?? '',
        signal.total_value ?? '', signal.known_total_value ?? '',
        signal.window_value_missing ?? '', (signal.date ?? '').slice(0, 10),
        (signal.window_start ?? '').slice(0, 10), signal.insider_count ?? '',
    ].join('|');
}

/** Fecha de operación más reciente de la fuente: entre TODAS las secciones
 *  (la tabla va limitada a 100 filas y filtrada por lado; un cluster o una
 *  gran compra posterior no puede quedar fuera de la frescura declarada).
 *  Las fechas futuras (caché anterior a la cuarentena) no cuentan: declarar
 *  «más reciente» una fecha de mañana es frescura inventada. */
export function latestInsiderDate(
    dates: Array<string | null | undefined>,
    todayIso: string,
): string | null {
    let latest: string | null = null;
    for (const raw of dates) {
        const date = raw?.slice(0, 10);
        if (!date || date > todayIso) continue;
        if (!latest || date > latest) latest = date;
    }
    return latest;
}

function dedupeSignals(signals: InsiderFeedSignal[], alreadySeen: ReadonlySet<string> = new Set()): InsiderFeedSignal[] {
    const seen = new Set(alreadySeen);
    return signals.filter((signal) => {
        // Misma regla: identidad visible, sin accession (copia re-presentada).
        const key = signalKey(signal);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

/** Filtros lado/periodo del feed. La pagina los pinta ARRIBA, bajo las
 *  pestanas Insider/Politicos, no enterrados tras el agregado por empresa. */
export function InsiderFeedFilters({ side, days }: { side: string; days: number }) {
    const t = useT();
    const SIDES = [
        ['all', t('insider.feed.sideAll')],
        ['buy', t('insider.feed.sideBuy')],
        ['sell', t('insider.feed.sideSell')],
    ] as const;
    const PERIODS = [
        [30, t('insider.feed.period30')],
        [90, t('insider.feed.period90')],
        [365, t('insider.feed.period365')],
    ] as const;
    return (
        <div className="flex flex-wrap items-center justify-between gap-2">
            <Filter build={(value) => href(value, days)} current={side as 'all' | 'buy' | 'sell'} label={t('insider.feed.filterSide')} options={SIDES} />
            <Filter build={(value) => href(side, value)} current={days as 30 | 90 | 365} label={t('insider.feed.filterPeriod')} options={PERIODS} />
        </div>
    );
}

export default function InsiderFeed({ feed, side, days, showFilters = true }: { feed: InsiderFeedResult | null; side: string; days: number; showFilters?: boolean }) {
    const t = useT();
    const f = useFormat();
    const router = useRouter();
    const [txPage, setTxPage] = useState(1);
    if (!feed || feed.status !== 'ok') {
        return (
            <section className="rounded-xl border border-gray-800 bg-surface-1 p-5 text-sm text-gray-400">
                {/* Callejón sin salida antes: el texto decía «Reintenta en unos
                    minutos» pero no ofrecía ninguna acción. El reintento
                    re-ejecuta las lecturas de la página. */}
                <p>{t('insider.feed.errorLoad')}</p>
                <Button className="mt-3 min-h-11" onClick={() => router.refresh()} type="button" variant="outline">
                    {t('common.actions.retry')}
                </Button>
            </section>
        );
    }
    // Cached responses from before quarantine must not flash unverified money.
    const rawTransactions = feed.transactions.map((tx) => tx.form === "PDMR" ? {...tx, price: null, value: null} : tx);
    const transactions = dedupeFeedTransactions(rawTransactions);
    const frontendDuplicates = rawTransactions.length - transactions.length;
    const clusters = dedupeSignals(feed.clusters);
    const totals = feed.totals;
    const bigBuys = dedupeSignals(feed.big_buys ?? []);
    // La misma compra no se pinta dos veces por calificar en dos secciones.
    const csuiteBuys = dedupeSignals(feed.c_suite_buys, new Set(bigBuys.map(signalKey)));
    const todayIso = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
    // Frescura del motor (toda la ventana deduplicada, sin filtro por lado ni
    // límite de filas); derivarla de las secciones visibles capadas declaraba
    // una fecha más antigua que la real. Respaldo para respuestas en caché
    // anteriores a estos campos: el máximo visible, como antes.
    const latestTxDate = feed.latest_transaction_date?.slice(0, 10) ?? latestInsiderDate(
        [
            ...transactions.map((tx) => tx.date),
            ...clusters.map((signal) => signal.date),
            ...bigBuys.map((signal) => signal.date),
            ...csuiteBuys.map((signal) => signal.date),
        ],
        todayIso,
    );
    const latestFilingDate = feed.latest_filing_date?.slice(0, 10) ?? null;
    // El aviso de antigüedad se mide contra cuándo se supo (filing), no
    // contra cuándo se operó: un Form 4 puede llegar 2 días hábiles después.
    const freshnessDate = latestFilingDate ?? latestTxDate;
    const latestAgeDays = freshnessDate
        ? Math.floor((Date.parse(todayIso) - Date.parse(freshnessDate)) / 86_400_000)
        : null;
    const txPages = Math.max(1, Math.ceil(transactions.length / FEED_PAGE_SIZE));
    const currentTxPage = Math.min(txPage, txPages);
    const visibleTransactions = transactions.slice((currentTxPage - 1) * FEED_PAGE_SIZE, currentTxPage * FEED_PAGE_SIZE);
    const txPager = txPages > 1 ? (
        <Pager label={t('insider.feed.operationsTitle')} onPage={setTxPage} page={currentTxPage} pages={txPages} total={transactions.length} />
    ) : null;
    return (
        <div className="flex flex-col gap-6">
            {showFilters ? <InsiderFeedFilters days={days} side={side} /> : null}

            <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                {[
                    [t('insider.feed.statBuys'), `${f.formatNumber(totals.buy_count, { maximumFractionDigits: 0 })} · ${typeof totals.buy_value === 'number' ? f.formatMarketCapUsd(totals.buy_value) : '—'}`],
                    [t('insider.feed.statSells'), `${f.formatNumber(totals.sell_count, { maximumFractionDigits: 0 })} · ${typeof totals.sell_value === 'number' ? f.formatMarketCapUsd(totals.sell_value) : '—'}`],
                    // Conteos del motor antes de capar/deduplicar secciones:
                    // la lista visible (10/20) no es el total del periodo.
                    [t('insider.feed.statClusters'), f.formatNumber(totals.clusters_count ?? clusters.length, { maximumFractionDigits: 0 })],
                    [t('insider.feed.statCsuite'), f.formatNumber(totals.c_suite_buys_count ?? csuiteBuys.length, { maximumFractionDigits: 0 })],
                ].map(([label, value]) => (
                    <div className="rounded-xl border border-gray-800 bg-surface-1 p-4" key={label}>
                        <dt className="text-xs text-gray-500">{label}</dt>
                        <dd className="mt-1 text-xl font-bold tabular-nums text-gray-100">{value}</dd>
                    </div>
                ))}
            </dl>
            <p className="-mt-3 text-xs text-gray-500">
                {t('insider.feed.totalsNote')}
                {((totals.duplicates_removed ?? 0) + frontendDuplicates) > 0 ? ` ${t('insider.feed.duplicatesRemoved', { count: f.formatNumber((totals.duplicates_removed ?? 0) + frontendDuplicates, { maximumFractionDigits: 0 }) })}` : ''}
            </p>
            {/* Las filas con fecha futura excluidas se avisan una sola vez,
                bajo la cabecera de /insider (antes salia tambien aqui y en
                el agregado: el mismo aviso dos veces en la pantalla). */}

            {clusters.length > 0 ? (
                <section className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                    <h2 className="text-base font-semibold text-gray-100">{t('insider.feed.clustersTitle')}</h2>
                    <ul className="mt-3 divide-y divide-gray-900 text-sm">
                        {clusters.map((cluster) => (
                            <SignalLine key={`${cluster.ticker}-${cluster.window_start}`} signal={cluster}>
                                <span className="text-gray-300">{t('insider.feed.insiders', { n: String(cluster.insider_count) })}</span>
                            </SignalLine>
                        ))}
                    </ul>
                </section>
            ) : null}

            {bigBuys.length > 0 ? (
                <section className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                    <h2 className="flex items-center gap-1 text-base font-semibold text-gray-100">{t('insider.feed.bigBuysTitle')}<InfoTip label={t('insider.feed.bigBuysTitle')}><p>{t('insider.feed.bigBuysNote')}</p></InfoTip></h2>
                    <ul className="mt-3 divide-y divide-gray-900 text-sm">
                        {bigBuys.map((buy) => (
                            <SignalLine key={`big-${buy.accession_number}-${buy.tx_line}`} signal={buy} />
                        ))}
                    </ul>
                </section>
            ) : null}

            {csuiteBuys.length > 0 ? (
                <section className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                    <h2 className="text-base font-semibold text-gray-100">{t('insider.feed.csuiteTitle')}</h2>
                    <ul className="mt-3 divide-y divide-gray-900 text-sm">
                        {csuiteBuys.map((buy) => (
                            <SignalLine key={`${buy.accession_number}-${buy.tx_line}`} signal={buy} />
                        ))}
                    </ul>
                </section>
            ) : null}

            <section className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                <h2 className="text-base font-semibold text-gray-100">{t('insider.feed.operationsTitle')}</h2>
                {latestTxDate ? (
                    <p className={`mt-1 text-sm ${latestAgeDays !== null && latestAgeDays > 4 ? 'font-medium text-gray-400' : 'text-gray-400'}`} role={latestAgeDays !== null && latestAgeDays > 4 ? 'status' : undefined}>
                        {t('insider.feed.latestOperation', { date: f.formatDate(latestTxDate) })}
                        {latestFilingDate && latestFilingDate !== latestTxDate
                            ? ` ${t('insider.feed.latestFiling', { date: f.formatDate(latestFilingDate) })}`
                            : ''}
                        {latestAgeDays !== null && latestAgeDays > 4 ? ` ${t('insider.feed.latestStale')}` : ''}
                    </p>
                ) : null}
                {transactions.length === 0 ? (
                    <p className="mt-3 text-sm text-gray-500">{t('insider.feed.emptyPeriod')}</p>
                ) : (
                    <>
                        {txPager}
                        <Table className="block md:table md:min-w-[720px]" regionLabel={t('insider.feed.operationsTitle')} regionClassName="mt-3">
                                <TableHeader className="hidden md:table-header-group">
                                    <TableRow className="border-gray-900 hover:bg-transparent">
                                        <TableHead className="py-1 pr-3 text-xs font-medium uppercase text-gray-500">{t('insider.feed.colTicker')}</TableHead>
                                        <TableHead className="px-3 py-1 text-xs font-medium uppercase text-gray-500">{t('insider.feed.colDate')}</TableHead>
                                        <TableHead className="px-3 py-1 text-xs font-medium uppercase text-gray-500">{t('insider.feed.colOperation')}</TableHead>
                                        <TableHead className="px-3 py-1 text-xs font-medium uppercase text-gray-500">{t('insider.feed.colInsider')}</TableHead>
                                        <TableHead className="px-3 py-1 text-xs font-medium uppercase text-gray-500">{t('insider.feed.colRole')}</TableHead>
                                        <TableHead className="px-3 py-1 text-right text-xs font-medium uppercase text-gray-500">{t('insider.feed.colShares')}</TableHead>
                                        <TableHead className="px-3 py-1 text-right text-xs font-medium uppercase text-gray-500">{t('insider.feed.colPrice')}</TableHead>
                                        <TableHead className="py-1 pl-3 text-right text-xs font-medium uppercase text-gray-500">{t('insider.feed.colAmount')}</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody className="block space-y-3 md:table-row-group md:space-y-0">
                                    {visibleTransactions.map((tx, index) => {
                                        const note = trancheNote(t, f, tx.tranches);
                                        return (
                                            <TableRow className="grid grid-cols-2 gap-x-3 gap-y-1 break-words rounded-lg border border-gray-800 bg-gray-900/50 p-3 max-md:[content-visibility:auto] max-md:[contain-intrinsic-size:auto_150px] md:table-row md:gap-0 md:rounded-none md:border-0 md:border-t md:border-gray-900 md:bg-transparent md:p-0" key={`${tx.accession_number}-${index}`}>
                                                <TableCell className="p-0 font-semibold md:table-cell md:py-2 md:pr-3">
                                                    <Link className="inline-flex min-h-11 min-w-11 items-center text-teal-300 hover:text-teal-200" href={`/insider?ticker=${tx.ticker}`}>
                                                        {tx.ticker}
                                                    </Link>
                                                    {issuerDisplayName(tx.ticker, tx.issuer_name) ? <span className="block max-w-56 break-words text-xs font-normal leading-5 text-gray-400" title={issuerDisplayName(tx.ticker, tx.issuer_name) ?? undefined}>{issuerDisplayName(tx.ticker, tx.issuer_name)}</span> : null}
                                                    {tx.form === 'PDMR' ? <span className="block text-xs font-normal text-gray-500">{t('insider.feed.pdmrBadge')}</span> : null}
                                                    {tx.form === 'CA-INSIDER' ? <span className="block text-xs font-normal text-gray-500">{t('insider.feed.canadaBadge')}</span> : null}
                                                </TableCell>
                                                <TableCell className="self-center whitespace-nowrap p-0 text-right text-xs tabular-nums text-gray-500 md:table-cell md:px-3 md:py-2 md:text-left md:text-sm md:text-gray-400">
                                                    {tx.date ? f.formatDate(tx.date) : '—'}
                                                </TableCell>
                                                <TableCell className={`self-center p-0 text-sm font-medium md:table-cell md:px-3 md:py-2 ${tx.side === 'compra' ? 'text-teal-300' : 'text-red-400'}`}>
                                                    {sideLabel(tx.side, t)}
                                                    {tx.rule_10b5_1 ? <span className="block text-xs font-normal text-gray-500">{t('insider.feed.plan10b51Badge')}</span> : null}
                                                </TableCell>
                                                <TableCell className="col-span-2 p-0 text-sm font-medium text-gray-100 md:table-cell md:px-3 md:py-2 md:font-normal">
                                                    {insiderName(tx.insider)}
                                                </TableCell>
                                                <TableCell className="col-span-2 p-0 text-xs text-gray-500 md:table-cell md:px-3 md:py-2 md:text-sm md:text-gray-400">
                                                    {insiderRole(tx.role, tx.officer_title, f.locale)}
                                                </TableCell>
                                                <TableCell className="whitespace-nowrap p-0 tabular-nums md:table-cell md:px-3 md:py-2 md:text-right">
                                                    <span className="block text-xs font-normal text-gray-500 md:hidden">{t('insider.feed.colShares')}</span>
                                                    {f.formatNumber(tx.shares ?? null, { maximumFractionDigits: 0 })}
                                                    {/* whitespace-normal: la celda fuerza nowrap para el numero, pero la nota
                                                        «{n} tramos · precio medio» (143px medido a 375px, 3-dic-2026)
                                                        supera la columna de ~136px y se cortaba. */}
                                                    {note ? <span className="block whitespace-normal text-xs font-normal text-gray-500">{note}</span> : null}
                                                </TableCell>
                                                <TableCell className="whitespace-nowrap p-0 tabular-nums md:table-cell md:px-3 md:py-2 md:text-right">
                                                    <span className="block text-xs font-normal text-gray-500 md:hidden">{t('insider.feed.colPrice')}</span>
                                                    {usd(f, tx.price, 2, txCurrency(tx))}
                                                </TableCell>
                                                <TableCell className="col-span-2 p-0 tabular-nums md:table-cell md:py-2 md:pl-3 md:text-right">
                                                    <span className="block text-xs font-normal text-gray-500 md:hidden">{t('insider.feed.colAmount')}</span>
                                                    <span className="whitespace-nowrap">
                                                        {tx.source_url ? (
                                                            <a
                                                                className="inline-flex min-h-11 min-w-11 items-center gap-1 text-gray-100 hover:text-teal-300"
                                                                href={tx.source_url}
                                                                rel="noopener noreferrer"
                                                                target="_blank"
                                                            >
                                                                {usd(f, tx.value, 0, txCurrency(tx))}
                                                                <ExternalLink aria-hidden="true" className="h-3 w-3" />
                                                            </a>
                                                        ) : (
                                                            usd(f, tx.value, 0, txCurrency(tx))
                                                        )}
                                                    </span>
                                                    {tx.form === 'PDMR' ? <span className="mt-1 block whitespace-normal text-xs font-normal text-gray-400 md:max-w-64">{t(tx.monetary_verification === 'inconsistent' ? 'insider.feed.monetaryInconsistent' : 'insider.feed.monetaryUnverified')}</span> : null}
                                                    {tx.currency == null && (tx.price != null || tx.value != null) ? (
                                                        <span className="block text-xs font-normal text-gray-500">{t('insider.feed.currencyMissing')}</span>
                                                    ) : null}
                                                    {tx.form === 'PDMR' ? (
                                                        <span className="mt-1 block whitespace-normal text-xs font-normal text-gray-500 md:hidden">{t('insider.feed.pdmrSource')}</span>
                                                    ) : null}
                                                    {tx.form === 'CA-INSIDER' ? (
                                                        <span className="mt-1 block whitespace-normal text-xs font-normal text-gray-500 md:hidden">
                                                            {t('insider.feed.canadaSourcePre')}
                                                            <a className="inline-flex min-h-11 min-w-11 items-center justify-center underline hover:text-teal-300" href="https://www.sedi.ca" rel="noopener noreferrer" target="_blank">SEDI</a>
                                                            {t('insider.feed.canadaSourcePost')}
                                                        </span>
                                                    ) : null}
                                                </TableCell>
                                            </TableRow>
                                        );
                                    })}
                                </TableBody>
                        </Table>
                        {txPager}
                    </>
                )}
            </section>
        </div>
    );
}
