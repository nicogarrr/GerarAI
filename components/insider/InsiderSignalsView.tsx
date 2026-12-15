'use client';

import { useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import { isValidCurrencyCode, type Formatters } from '@/lib/format';
import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ExternalLink, Search, Users } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { Pagination } from '@/components/ui/pagination';
import { clampPage, pageCount } from '@/lib/ux/pagination';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { formatRecordValue, type DataRecord } from '@/components/data/RecordViews';
import type { InsiderFilingsResult, InsiderSignalsResult } from '@/lib/actions/insider.actions';
import { loadMoreInsiderFilings } from '@/lib/actions/insider.actions';
import type { InsiderFilingEntry, InsiderFilingTransaction } from '@/lib/actions/insider.actions';
import { insiderCodeLabel, insiderName, insiderRole, signalLabel, signalTooltip } from '@/lib/insider/format';
import { analyzedCountCopy, degradedCopy, persistedSourceCopy, durableReadCopy } from '@/lib/insider-status-copy';

interface InsiderSignalsViewProps {
    initialTicker: string;
    initialResult: InsiderSignalsResult | null;
    /** Filings Form 4/4-A persistidos (GET /api/insider/filings). */
    initialFilings?: InsiderFilingsResult | null;
}

function signalTone(signal: unknown): 'default' | 'outline' {
    return signal === 'cluster_buy' || signal === 'c_suite_buy' || signal === 'big_buy'
        ? 'default'
        : 'outline';
}

function moneyText(f: Formatters, value: unknown): string {
    if (typeof value !== 'number' || !Number.isFinite(value)) return formatRecordValue(value);
    return f.formatPrice(value, 'USD', { minimumFractionDigits: 0, maximumFractionDigits: 0 });
}

// Las señales agregadas de la SEC tienen un contrato en USD. En cambio,
// /insider/filings informa la divisa por operación y puede no conocerla.
function FilingAmounts({ form, tx }: { form: string; tx: InsiderFilingTransaction }) {
    const ti = useT();
    const f = useFormat();
    const withheld = form === 'PDMR' || Boolean(tx.monetary_verification);
    const code = typeof tx.currency === 'string' ? tx.currency.trim() : null;
    const currency = isValidCurrencyCode(code) ? code : null;

    function money(value: number | null | undefined, unitPrice = false) {
        if (withheld || value == null || !Number.isFinite(value)) return null;
        const precision = unitPrice
            ? { minimumFractionDigits: 2, maximumFractionDigits: 6 }
            : { minimumFractionDigits: 0, maximumFractionDigits: 0 };
        const options = value !== 0 && Math.abs(value) < (unitPrice ? 0.01 : 1)
            ? { maximumSignificantDigits: 4 }
            : precision;
        return currency ? f.formatPrice(value, currency, options) : f.formatNumber(value, options);
    }

    const price = money(tx.aggregate_principal ? tx.conversion_price : tx.price, true);
    const amount = !tx.aggregate_principal && tx.value === 0 && tx.code !== 'P' && tx.code !== 'S' ? null : money(tx.value);
    // En deuda convertible, shares es principal, nunca un número de acciones.
    const debt = tx.aggregate_principal && [
        amount && ti('insider.principal', { value: amount }),
        price && ti('insider.conversion', { price }),
        tx.underlying_shares != null && ti('insider.underlying', { n: f.formatNumber(tx.underlying_shares, { maximumFractionDigits: 0 }) }),
    ].filter(Boolean).join(' · ');
    return (
        <>
            {withheld && (
                <span className="text-gray-400">{ti(tx.monetary_verification === 'inconsistent' ? 'insider.feed.monetaryInconsistent' : 'insider.feed.monetaryUnverified')}</span>
            )}
            {tx.aggregate_principal ? (
                debt ? <span className="tabular-nums text-gray-300">{debt}</span> : null
            ) : (
                <>
                    <span className="tabular-nums text-gray-300">{ti('insider.shares', { n: f.formatNumber(tx.shares ?? null, { maximumFractionDigits: 0 }) })}</span>
                    {price && <span className="tabular-nums text-gray-300">{price}</span>}
                    {amount && <span className="tabular-nums text-gray-100">{amount}</span>}
                </>
            )}
            {!currency && (price || amount) && <span className="text-gray-500">{ti('insider.feed.currencyMissing')}</span>}
        </>
    );
}

function formBadge(ti: TFunction, form: unknown): { label: string; amended: boolean } | null {
    if (typeof form !== 'string' || !form) return null;
    if (form.endsWith('/A')) return { label: ti('insider.formBadge.amended', { form }), amended: true };
    return { label: ti('insider.formBadge.form', { form }), amended: false };
}

function secLink(sourceUrl: unknown): string | null {
    return typeof sourceUrl === 'string' && sourceUrl.startsWith('https://') ? sourceUrl : null;
}

function formatFetchedAt(f: Formatters, value: unknown, ti: TFunction): string {
    if (typeof value !== 'string' || !value) return ti('signals.noDate');
    return f.formatUserDateTime(value);
}

/** Fechas de Form 4: son días del calendario EDGAR (US), no instantes. Se
 *  formatean sin timeZone para que el día salga siempre igual (parseo local +
 *  formato local es invariante de zona). */
function filingDateText(f: Formatters, value: unknown): string {
    return typeof value === 'string' && value ? f.formatDate(value) : formatRecordValue(value);
}

/** Contadores del backend: enteros con separadores es-ES. */
function countText(f: Formatters, value: unknown): string {
    return typeof value === 'number' ? f.formatNumber(value, { maximumFractionDigits: 0 }) : formatRecordValue(value);
}

/** Identidad de la señal: el backend no manda id, así que se compone con los
 *  campos que la definen. `cluster_buy` agrupa a varios insiders en una
 *  ventana; `big_buy`/`c_suite_buy` son compras sueltas de una persona en una
 *  fecha y un formulario. El monitor reordena la lista en cada lectura, así que
 *  `key={index}` hacía que React reutilizara el nodo de otra compra. */
function signalKey(signal: DataRecord): string {
    const type = String(signal.signal ?? 'senal');
    const date = String(signal.date ?? signal.window_start ?? '');
    const form = String(signal.form ?? '');
    const subject = Array.isArray(signal.insiders)
        ? `${String(signal.ticker ?? '')}:${signal.insiders.join('|')}`
        : `${String(signal.insider ?? '')}:${String(signal.source_url ?? '')}`;
    // Identidad por transaccion: dos compras codigo P del mismo insider en la
    // misma fecha (lotes distintos, mismo o distinto fichero) NO comparten
    // clave. accession+line es la identidad estable del backend; shares/price/
    // value (campos de ejecucion) cubren respuestas antiguas sin esos campos.
    const execution = [
        String(signal.accession_number ?? ''),
        String(signal.tx_line ?? ''),
        String(signal.shares ?? ''),
        String(signal.price ?? ''),
        String(signal.value ?? ''),
    ].join(':');
    return `${type}|${subject}|${date}|${form}|${execution}|${formatRecordValue(signal.detail)}`;
}

/** Filings por página (mismo tamaño que la lectura inicial y que `loadMoreInsiderFilings`). */
const FILINGS_PAGE_SIZE = 20;

export default function InsiderSignalsView({ initialTicker, initialResult, initialFilings }: InsiderSignalsViewProps) {
    const ti = useT();
    const router = useRouter();
    const [ticker, setTicker] = useState(initialTicker);

    const handleSearch = (event: React.FormEvent) => {
        event.preventDefault();
        const clean = ticker.trim().toUpperCase();
        if (!clean) return;
        router.push(`/insider?ticker=${encodeURIComponent(clean)}`);
    };

    // Reset only results when the initial ordering changes. The search stays
    // mounted so text and focus survive an asynchronous same-ticker refresh.
    const filingsScope = JSON.stringify([
        initialTicker, initialFilings?.status, initialFilings?.total ?? initialFilings?.count,
        initialFilings?.filings.map((filing) => filing.accession_number),
    ]);
    return (
        <div className="grid w-full min-w-0 grid-cols-1 gap-6">
            <form aria-label={ti('insider.searchFormAria')} onSubmit={handleSearch} className="flex w-full max-w-md items-start gap-2">
                <TickerSearchInput
                    value={ticker}
                    onValueChange={setTicker}
                    onSelect={(stock) => router.push(`/insider?ticker=${encodeURIComponent(stock.symbol.toUpperCase())}`)}
                    placeholder={ti('insider.search.placeholder')}
                    ariaLabel={ti('insider.searchPlaceholder')}
                    className="h-11 w-full bg-gray-900"
                />
                <Button type="submit" className="h-11 shrink-0 gap-2">
                    <Search aria-hidden="true" className="h-4 w-4" />
                    {ti('insider.search.submit')}
                </Button>
            </form>
            <InsiderResults
                key={filingsScope}
                initialTicker={initialTicker}
                initialResult={initialResult}
                initialFilings={initialFilings}
            />
        </div>
    );
}

function InsiderResults({ initialTicker, initialResult, initialFilings }: InsiderSignalsViewProps) {
    const ti = useT();
    const f = useFormat();
    const signals: DataRecord[] = Array.isArray(initialResult?.signals)
        ? (initialResult.signals as DataRecord[])
        : [];

    // Copy de la lectura durable degradada, resuelto una vez: el `reason` del
    // backend es el nombre de la excepción (`OperationalError`), opaco a pelo.
    const [extraFilings, setExtraFilings] = useState<InsiderFilingEntry[]>([]);
    const [filingsLoading, setFilingsLoading] = useState(false);
    const [filingsError, setFilingsError] = useState(false);
    const baseFilings = initialFilings?.filings ?? [];
    const knownAccessions = new Set(baseFilings.map((filing) => filing.accession_number));
    const filings = [...baseFilings, ...extraFilings.filter((filing) => !knownAccessions.has(filing.accession_number))];
    const filingsTotal = initialFilings?.total ?? initialFilings?.count ?? filings.length;

    // Paginación numerada (sin scroll infinito): el servidor
    // sirve por offset, así que se piden solo los filings que faltan hasta el
    // final de la página pedida y se muestran los de esa página.
    const [filingsPage, setFilingsPage] = useState(1);
    const filingsPages = pageCount(filingsTotal, FILINGS_PAGE_SIZE);
    const filingsPageNow = clampPage(filingsPage, filingsPages);
    const visibleFilings = filings.slice((filingsPageNow - 1) * FILINGS_PAGE_SIZE, filingsPageNow * FILINGS_PAGE_SIZE);

    async function goToFilingsPage(target: number) {
        if (filingsLoading || !initialTicker) return;
        const page = clampPage(target, filingsPages);
        const needed = Math.min(page * FILINGS_PAGE_SIZE, filingsTotal);
        setFilingsError(false);
        if (filings.length >= needed) {
            setFilingsPage(page);
            return;
        }
        setFilingsLoading(true);
        try {
            const fetched: InsiderFilingEntry[] = [];
            while (filings.length + fetched.length < needed) {
                const next = await loadMoreInsiderFilings(initialTicker, filings.length + fetched.length);
                if (next.status !== 'ok') throw new Error(next.reason ?? next.status);
                if (next.filings.length === 0) break;
                fetched.push(...next.filings);
            }
            setExtraFilings((current) => [...current, ...fetched]);
            if (filings.length + fetched.length < needed) {
                // El total puede estar desactualizado: no avanzar a una página
                // incompleta ni confundir una respuesta vacía con éxito.
                setFilingsError(true);
                return;
            }
            setFilingsPage(page);
        } catch {
            // La página no cambia: se queda la actual y se avisa.
            setFilingsError(true);
        } finally {
            setFilingsLoading(false);
        }
    }

    const durable = initialFilings && initialFilings.status !== 'ok'
        ? durableReadCopy(initialFilings, f.locale)
        : null;

    // Una sola vista: las señales son insignias sobre su filing, no una
    // segunda lista que repite las mismas operaciones. Solo las señales sin
    // filing cargado (cluster, o fuera de la página) salen como fila propia,
    // dentro de la misma tarjeta.
    const loadedAccessions = new Set(filings.map((filing) => filing.accession_number));
    const signalMatchesFiling = (signal: DataRecord) =>
        typeof signal.accession_number === 'string' &&
        loadedAccessions.has(signal.accession_number) &&
        filings.some(
            (filing) =>
                filing.accession_number === signal.accession_number &&
                filing.transactions.some((tx) => !signal.insider || tx.insider === signal.insider),
        );
    const unmatchedSignals = signals.filter((signal) => !signalMatchesFiling(signal));
    const signalsForFiling = (accession: string) =>
        signals.filter((signal) => signal.accession_number === accession && signalMatchesFiling(signal));
    const hasFilings = Boolean(
        initialTicker && initialFilings && initialFilings.status === 'ok' && initialFilings.filings.length > 0,
    );

    const signalRow = (signal: DataRecord) => (
        <li key={signalKey(signal)} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-gray-700/50 bg-gray-900/50 p-3 text-sm">
            <Badge variant={signalTone(signal.signal)} title={signalTooltip(typeof signal.signal === 'string' ? signal.signal : null, f.locale)}>
                {signalLabel(typeof signal.signal === 'string' ? signal.signal : null, f.locale)}
            </Badge>
            <span className="text-xs text-gray-500">{filingDateText(f, signal.date ?? signal.window_start)}</span>
            <span className="text-gray-200">
                {formatRecordValue(signal.insider ?? (Array.isArray(signal.insiders) ? signal.insiders.join(', ') : null))}
                {signal.officer_title ?? signal.role ? (
                    <span className="block text-xs text-gray-500">
                        {insiderRole(
                            typeof signal.role === 'string' ? signal.role : null,
                            typeof signal.officer_title === 'string' ? signal.officer_title : null, f.locale
                        )}
                    </span>
                ) : null}
            </span>
            <span className="font-semibold text-gray-100">{moneyText(f, signal.value ?? signal.total_value)}</span>
            <span className="w-full text-sm text-gray-400">{formatRecordValue(signal.detail, ti)}</span>
            {formBadge(ti, signal.form) ? <Badge variant="outline">{formBadge(ti, signal.form)!.label}</Badge> : null}
            {signal.multi_reporter === true ? <span className="text-xs text-gray-500">{ti('insider.multiReporter')}</span> : null}
            {secLink(signal.source_url) ? (
                <a href={secLink(signal.source_url)!} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-1 text-xs text-teal-300 hover:text-teal-200 hover:underline sm:min-h-0">
                    {ti('insider.viewSecFiling')} <ExternalLink aria-hidden="true" className="h-3 w-3" />
                </a>
            ) : null}
        </li>
    );

    const filingsSection = hasFilings ? (
        <>
                <ul className="space-y-2">
                    {visibleFilings.map((filing) => (
                        <li key={filing.accession_number} className="rounded-lg border border-gray-800 p-3 text-sm">
                            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                                {typeof filing.form === 'string' && filing.form ? (
                                    // «Form 4» como en las señales; la enmienda
                                    // lleva su propio badge al lado, sin duplicar.
                                    <Badge variant="outline">{ti('insider.formBadge.form', { form: filing.form })}</Badge>
                                ) : null}
                                {filing.is_amendment ? <Badge>{ti('insider.filings.amendment')}</Badge> : null}
                                {signalsForFiling(filing.accession_number).map((signal) => (
                                    <Badge key={signalKey(signal)} variant={signalTone(signal.signal)} title={signalTooltip(typeof signal.signal === 'string' ? signal.signal : null, f.locale)}>
                                        {signalLabel(typeof signal.signal === 'string' ? signal.signal : null, f.locale)}
                                    </Badge>
                                ))}
                                <span className="font-mono text-gray-300">
                                    {filingDateText(f, filing.filing_date)}
                                </span>
                                {secLink(filing.source_url) ? (
                                    <a
                                        href={secLink(filing.source_url)!}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="inline-flex min-h-11 items-center gap-1 text-xs text-teal-300 hover:text-teal-200 hover:underline sm:min-h-0"
                                    >
                                        {ti('insider.viewSecFiling')} <ExternalLink aria-hidden="true" className="h-3 w-3" />
                                    </a>
                                ) : null}
                            </div>
                            {filing.transactions.length > 0 ? (
                                <ul className="mt-2 space-y-1">
                                    {filing.transactions.map((tx, index) => (
                                        <li className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs" key={index}>
                                            <span className="font-semibold text-gray-100">{insiderName(tx.insider)}</span>
                                            <span className="text-gray-400">{insiderRole(tx.role, tx.officer_title, f.locale)}</span>
                                            <span className={tx.code === 'P' ? 'text-teal-300' : tx.code === 'S' ? 'text-red-400' : 'text-gray-400'}>
                                                {insiderCodeLabel(tx.code, ti)}
                                                {tx.is_derivative ? ` · ${ti('insider.derivative')}` : ''}
                                                {tx.security_title ? ` · ${tx.security_title}` : ''}
                                                {tx.rule_10b5_1 ? ` · ${ti('insider.plan10b51')}` : ''}
                                            </span>
                                            <FilingAmounts form={filing.form} tx={tx} />
                                        </li>
                                    ))}
                                </ul>
                            ) : (
                                <p className="mt-2 text-xs text-gray-500">{ti('insider.filings.noTransactions')}</p>
                            )}
                        </li>
                    ))}
                </ul>
                <div className="mt-4 flex flex-col gap-2 text-xs text-gray-500">
                    <span className="text-center">
                        {ti('insider.filings.showing', {
                            from: (filingsPageNow - 1) * FILINGS_PAGE_SIZE + 1,
                            to: (filingsPageNow - 1) * FILINGS_PAGE_SIZE + visibleFilings.length,
                            total: filingsTotal,
                        })}
                    </span>
                    {filingsError ? (
                        <span className="text-center text-red-400" role="alert">
                            {ti('insider.filings.loadMoreError')}
                        </span>
                    ) : null}
                    <Pagination
                        busy={filingsLoading}
                        label={ti('insider.filings.paginationLabel')}
                        onPageChange={(target) => void goToFilingsPage(target)}
                        page={filingsPageNow}
                        pages={filingsPages}
                    />
                </div>
        </>
    ) : null;

    return (
        <>

            {initialTicker && (!initialResult || !initialFilings || durable) ? (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gray-700/60 bg-surface-1 px-4 py-2">
                    <div className="min-w-0 flex-1 basis-64 text-sm text-gray-300" role="alert">
                        {!initialResult ? (
                            <p>{ti('insider.loadError', { ticker: initialTicker })}</p>
                        ) : !initialFilings ? (
                            <p>{ti('insider.filings.paginationLabel')} · {ti('insider.partialRead')}</p>
                        ) : null}
                        {durable ? (
                            <p>
                                {durable.header}
                                {durable.detail ? (
                                    <span className="block text-xs text-gray-400">
                                        {ti('insider.technicalDetail', { detail: durable.detail })}
                                    </span>
                                ) : null}
                            </p>
                        ) : null}
                    </div>
                    <ResearchRetryButton
                        className={buttonVariants({ variant: 'outline', size: 'sm', className: 'min-h-11' })}
                        label={ti('common.actions.retry')}
                    />
                </div>
            ) : null}

            {!initialTicker || !initialResult ? null : initialResult.source === 'persisted' && ['unavailable', 'degraded'].includes(initialResult.status) ? (
                <p role="status" className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-6 text-sm text-gray-300">
                    {initialResult.status === 'degraded' ? ti('insider.savedSignalsReadFailed') : ti('insider.savedSignalsUnavailable')}
                </p>
            ) : initialResult.status === 'unavailable' ? (
                <div className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-6 text-sm text-gray-300">
                    {/* unavailable solo se devuelve cuando el ticker no resuelve CIK en EDGAR:
                        eso prueba «no es emisor SEC US», nada mas. La reason estable
                        («not a US SEC filer») ya la dice la cabecera; otra reason seria detalle. */}
                    <p>{ti('insider.notSecFiler', { ticker: initialTicker })}</p>
                    {typeof initialResult.reason === 'string' &&
                    initialResult.reason &&
                    initialResult.reason !== 'not a US SEC filer' ? (
                        <p className="mt-2 text-xs text-gray-400/80">
                            {ti('insider.technicalDetail', { detail: formatRecordValue(initialResult.reason) })}
                        </p>
                    ) : null}
                </div>
            ) : initialResult.status === 'degraded' ? (
                // F234: «AAPL: degraded» a pelo no decía nada. El backend ya
                // devuelve cuántos Form 4 se escanearon y cuántos fallaron:
                // un estado técnico se explica con sus números, nunca con la
                // palabra cruda. Y se deja claro que no es un «sin actividad».
                <div className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-6 text-sm text-gray-300">
                    <p>
                        {degradedCopy(initialTicker, initialResult, (v) => countText(f, v), f.locale).header}{' '}
                        {ti('insider.degraded.readFailureNote')}{' '}
                        {initialFilings && initialFilings.status === 'ok' && initialFilings.filings.length > 0
                            /* Con filings guardados debajo, «reintenta más tarde» a pelo
                               contradecía la lista visible: el aviso declara que la lectura
                               en vivo falló y que debajo está la copia guardada. */
                            ? ti('insider.degraded.savedBelow', { count: countText(f, initialFilings.total ?? initialFilings.filings.length) })
                            : ti('insider.degraded.retryLater')}
                    </p>
                    {degradedCopy(initialTicker, initialResult, (v) => countText(f, v), f.locale).detail ? (
                        <p className="mt-2 text-xs text-gray-400/80">
                            {ti('insider.technicalDetail', { detail: degradedCopy(initialTicker, initialResult, (v) => countText(f, v), f.locale).detail! })}
                        </p>
                    ) : null}
                </div>
            ) : (
                // ok y partial: las señales parseadas son reales; partial las
                // muestra con su aviso de cobertura incompleta.
                <>
                    {initialResult.status === 'partial' && initialResult.source !== 'persisted' ? (
                        <p className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-6 text-sm text-gray-300">
                            {(initialResult.filings_failed ?? 0) > 0 ? (
                                <>
                                    {ti('insider.partialReadIncomplete', {
                                        ticker: initialTicker,
                                        parsed: countText(f, initialResult.filings_parsed),
                                        scanned: countText(f, initialResult.filings_scanned),
                                        failed: countText(f, initialResult.filings_failed),
                                    })}{' '}
                                </>
                            ) : null}
                            {Array.isArray(initialResult.warnings) && initialResult.warnings.length
                                ? `${initialTicker}: ${initialResult.warnings.join(' ')}`
                                : null}
                        </p>
                    ) : null}
                    {persistedSourceCopy(initialTicker, initialResult, (v) => countText(f, v), f.locale) ? (
                        <p className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-6 text-sm text-gray-300">
                            {persistedSourceCopy(initialTicker, initialResult, (v) => countText(f, v), f.locale)}
                        </p>
                    ) : null}
                    <Card>
                        <CardHeader className="flex flex-col gap-3 space-y-0 border-b border-gray-700/50 pb-4 sm:flex-row sm:items-center sm:justify-between">
                            <div className="flex items-center gap-3">
                                <Users aria-hidden="true" className="h-5 w-5 text-teal-400" />
                                <div>
                                    <CardTitle className="text-lg font-semibold text-gray-100">
                                        {ti('insider.signals.title')} ·{' '}
                                        <Link
                                            href={`/research/${encodeURIComponent(initialTicker)}`}
                                            className="relative font-mono text-teal-300 before:absolute before:-inset-x-1.5 before:-inset-y-3.5 before:content-[''] hover:text-teal-200 hover:underline"
                                        >
                                            {initialTicker}
                                        </Link>
                                    </CardTitle>
                                    <CardDescription className="mt-0.5 text-sm text-gray-500">
                                        {ti('insider.signals.description', {
                                            signals: f.formatCount(signals.length, ti('insider.signals.unit'), ti('insider.signals.unitPlural')),
                                            buys: countText(f, initialResult.buy_count),
                                            scanned: countText(f, initialResult.filings_scanned ?? (initialFilings?.status === 'ok' ? filingsTotal : null)),
                                            date: formatFetchedAt(f, (initialResult.provenance as Record<string, unknown> | undefined)?.fetched_at ?? initialResult.fetched_at, ti),
                                        })}
                                    </CardDescription>
                                </div>
                            </div>
                        </CardHeader>
                        <CardContent className="min-w-0 pt-4">
                            {unmatchedSignals.length ? (
                                <ul className="mb-4 space-y-2">{unmatchedSignals.map(signalRow)}</ul>
                            ) : null}
                            {hasFilings ? filingsSection : signals.length === 0 ? (
                                <p className="text-sm text-gray-500">
                                    {initialTicker}: {initialResult.source === 'persisted' ? ti('insider.noSavedSignals') : (
                                        <>{ti('insider.noSignals')} ({analyzedCountCopy(initialResult.status, initialResult, (v) => countText(f, v), f.locale)}).</>
                                    )}
                                </p>
                            ) : null}
                        </CardContent>
                    </Card>
                </>
            )}
            {hasFilings && !(initialResult && !['unavailable', 'degraded'].includes(initialResult.status)) ? (
                <Card>
                    <CardHeader className="border-b border-gray-700/50 pb-4">
                        <CardTitle className="flex flex-wrap items-baseline justify-between gap-x-3 text-base font-semibold text-gray-100">
                            <span>{ti('insider.filings.title', { count: countText(f, filingsTotal) })}</span>
                            <span className="font-mono text-sm text-gray-300">{initialTicker}</span>
                        </CardTitle>
                    </CardHeader>
                    <CardContent className="pt-4">{filingsSection}</CardContent>
                </Card>
            ) : null}
        </>
    );
}
