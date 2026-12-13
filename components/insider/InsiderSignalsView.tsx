'use client';

import { useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import type { Formatters } from '@/lib/format';
import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ExternalLink, Search, Users } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Pagination } from '@/components/ui/pagination';
import { clampPage, pageCount } from '@/lib/ux/pagination';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { formatRecordValue, type DataRecord } from '@/components/data/RecordViews';
import type { InsiderFilingsResult, InsiderSignalsResult } from '@/lib/actions/insider.actions';
import { loadMoreInsiderFilings } from '@/lib/actions/insider.actions';
import type { InsiderFilingEntry } from '@/lib/actions/insider.actions';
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
    const f = useFormat();
    const router = useRouter();
    const [ticker, setTicker] = useState(initialTicker);

    const handleSearch = (event: React.FormEvent) => {
        event.preventDefault();
        const clean = ticker.trim().toUpperCase();
        if (!clean) return;
        router.push(`/insider?ticker=${encodeURIComponent(clean)}`);
    };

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

            {/* Solo fallos que afectan a la lectura, no telemetría del monitor. */}
            {initialTicker ? (
                <div className="flex flex-wrap items-center gap-2">
                    {(!initialResult || !initialFilings) ? (
                        <span className="text-xs text-amber-300">{ti('insider.partialRead')}</span>
                    ) : null}
                    {durable ? (
                        <span className="max-w-xl text-xs leading-5 text-amber-300">
                            {durable.header}
                            {durable.detail ? (
                                <span className="block text-amber-300/80">
                                    {ti('insider.technicalDetail', { detail: durable.detail })}
                                </span>
                            ) : null}
                        </span>
                    ) : null}
                </div>
            ) : null}

            {!initialTicker ? null : !initialResult ? (
                <p className="rounded-lg border border-red-900/50 bg-red-950/20 p-6 text-sm text-red-200">
                    {ti('insider.loadError', { ticker: initialTicker })}
                </p>
            ) : initialResult.source === 'persisted' && ['unavailable', 'degraded'].includes(initialResult.status) ? (
                <p role="status" className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-6 text-sm text-amber-200">
                    {initialResult.status === 'degraded' ? ti('insider.savedSignalsReadFailed') : ti('insider.savedSignalsUnavailable')}
                </p>
            ) : initialResult.status === 'unavailable' ? (
                <div className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-6 text-sm text-amber-200">
                    {/* unavailable solo se devuelve cuando el ticker no resuelve CIK en EDGAR:
                        eso prueba «no es emisor SEC US», nada mas. La reason estable
                        («not a US SEC filer») ya la dice la cabecera; otra reason seria detalle. */}
                    <p>{ti('insider.notSecFiler', { ticker: initialTicker })}</p>
                    {typeof initialResult.reason === 'string' &&
                    initialResult.reason &&
                    initialResult.reason !== 'not a US SEC filer' ? (
                        <p className="mt-2 text-xs text-amber-300/80">
                            {ti('insider.technicalDetail', { detail: formatRecordValue(initialResult.reason) })}
                        </p>
                    ) : null}
                </div>
            ) : initialResult.status === 'degraded' ? (
                // F234: «AAPL: degraded» a pelo no decía nada. El backend ya
                // devuelve cuántos Form 4 se escanearon y cuántos fallaron:
                // un estado técnico se explica con sus números, nunca con la
                // palabra cruda. Y se deja claro que no es un «sin actividad».
                <div className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-6 text-sm text-amber-200">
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
                        <p className="mt-2 text-xs text-amber-300/80">
                            {ti('insider.technicalDetail', { detail: degradedCopy(initialTicker, initialResult, (v) => countText(f, v), f.locale).detail! })}
                        </p>
                    ) : null}
                </div>
            ) : (
                // ok y partial: las señales parseadas son reales; partial las
                // muestra con su aviso de cobertura incompleta.
                <>
                    {initialResult.source === 'persisted' ? (
                        <p role="status" className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-6 text-sm text-amber-200">
                            {ti('insider.savedSignalsSample')}
                        </p>
                    ) : initialResult.status === 'partial' ? (
                        <p className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-6 text-sm text-amber-200">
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
                        <p className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-6 text-sm text-amber-200">
                            {persistedSourceCopy(initialTicker, initialResult, (v) => countText(f, v), f.locale)}
                        </p>
                    ) : null}
                    {signals.length === 0 ? (
                        <p className="rounded-lg border border-dashed border-gray-800 p-6 text-sm text-gray-500">
                            {initialTicker}: {initialResult.source === 'persisted' ? ti('insider.noSavedSignals') : (
                                <>{ti('insider.noSignals')} ({analyzedCountCopy(initialResult.status, initialResult, (v) => countText(f, v), f.locale)}).</>
                            )}
                        </p>
                    ) : (
                <Card>
                    <CardHeader className="flex flex-col gap-3 space-y-0 border-b border-gray-700/50 pb-4 sm:flex-row sm:items-center sm:justify-between">
                        <div className="flex items-center gap-3">
                            <Users aria-hidden="true" className="h-5 w-5 text-teal-400" />
                            <div>
                                <CardTitle className="text-lg font-semibold text-gray-100">
                                    {ti('insider.signals.title')} ·{' '}
                                    {/* Enlace inline aislado dentro del título: pseudo-expansión
                                        before:-inset-y-3.5/-x-1.5 (patrón de /temas). La caja del enlace
                                        mide ~20px (Auditoría 18-nov-2026, Chrome): con -inset-y-2 el área
                                        efectiva medida era 36px y con -inset-y-3 ~43px por el redondeo de
                                        borde del barrido; ±14px dan ~48px medidos. No hay otro destino
                                        interactivo en la cabecera (encima padding p-6, debajo descripción
                                        no interactiva). */}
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
                                        scanned: countText(f, initialResult.filings_scanned),
                                        // La clave ya trae el prefijo «datos al {date}»: se pasa la fecha
                                        // formateada a pelo; ti('signals.asOf') la duplicaba («datos al Datos al»).
                                        date: formatFetchedAt(f, (initialResult.provenance as Record<string, unknown> | undefined)?.fetched_at ?? initialResult.fetched_at, ti),
                                    })}
                                </CardDescription>
                            </div>
                        </div>
                        <div className="flex flex-wrap gap-2">
                            <Badge>cluster</Badge>
                            <Badge variant="outline">C-suite</Badge>
                        </div>
                    </CardHeader>
                    <CardContent className="min-w-0 pt-4">
                        {/* Una sola tabla responsiva (decisión de diseño, 2026-11-14): fila
                            tarjeta debajo de md, fila de tabla desde md; una señal = una fila. */}
                        <Table className="block md:table" regionLabel={ti('insider.signals.tableRegion')}>
                            <TableCaption className="sr-only">{ti('insider.signals.tableCaption')}</TableCaption>
                            <TableHeader className="hidden md:table-header-group">
                                <TableRow className="border-gray-700 hover:bg-transparent">
                                    <TableHead className="text-xs font-semibold uppercase text-gray-500">{ti('insider.signal')}</TableHead>
                                    <TableHead className="text-xs font-semibold uppercase text-gray-500">{ti('insider.date')}</TableHead>
                                    <TableHead className="text-xs font-semibold uppercase text-gray-500">{ti('insider.insider')}</TableHead>
                                    <TableHead className="text-right text-xs font-semibold uppercase text-gray-500">{ti('insider.value')}</TableHead>
                                    <TableHead className="text-xs font-semibold uppercase text-gray-500">{ti('insider.detail')}</TableHead>
                                </TableRow>
                            </TableHeader>
                            <TableBody className="block space-y-3 md:table-row-group md:space-y-0">
                                {signals.map((signal) => (
                                    <TableRow key={signalKey(signal)} className="grid grid-cols-2 gap-x-3 gap-y-1 break-words rounded-lg border border-gray-700/50 bg-gray-900/50 p-3 md:table-row md:gap-0 md:rounded-none md:border-0 md:border-b md:bg-transparent md:p-0">
                                        <TableCell className="self-center p-0 md:table-cell md:px-3 md:py-2">
                                            <span className="block text-xs text-gray-500 md:hidden">{ti('insider.signal')}</span>
                                            <Badge
                                                variant={signalTone(signal.signal)}
                                                title={signalTooltip(typeof signal.signal === 'string' ? signal.signal : null, f.locale)}
                                            >
                                                {signalLabel(typeof signal.signal === 'string' ? signal.signal : null, f.locale)}
                                            </Badge>
                                        </TableCell>
                                        <TableCell className="self-center p-0 text-right text-xs text-gray-500 md:table-cell md:px-3 md:py-2 md:text-left md:text-sm md:text-gray-300">
                                            <span className="block text-xs text-gray-500 md:hidden">{ti('insider.date')}</span>
                                            {filingDateText(f, signal.date ?? signal.window_start)}
                                        </TableCell>
                                        <TableCell className="col-span-2 p-0 text-sm text-gray-200 md:table-cell md:px-3 md:py-2">
                                            <span className="block text-xs text-gray-500 md:hidden">{ti('insider.insider')}</span>
                                            {formatRecordValue(signal.insider)}
                                            {signal.officer_title ?? signal.role ? (
                                                <span className="block text-xs text-gray-500">
                                                    {/* Mismo mapa de cargos que el feed: aquí salía el título SEC en crudo (Tester 6). */}
                                                    {insiderRole(
                                                        typeof signal.role === 'string' ? signal.role : null,
                                                        typeof signal.officer_title === 'string' ? signal.officer_title : null, f.locale
                                                    )}
                                                </span>
                                            ) : null}
                                        </TableCell>
                                        <TableCell className="p-0 text-sm font-semibold text-gray-100 md:table-cell md:px-3 md:py-2 md:text-right">
                                            <span className="block text-xs font-normal text-gray-500 md:hidden">{ti('insider.value')}</span>
                                            {moneyText(f, signal.value ?? signal.total_value)}
                                        </TableCell>
                                        <TableCell className="col-span-2 p-0 text-sm text-gray-400 md:table-cell md:max-w-md md:px-3 md:py-2">
                                            <span className="block text-xs text-gray-500 md:hidden">{ti('insider.detail')}</span>
                                            <span className="line-clamp-3">{formatRecordValue(signal.detail, ti)}</span>
                                            <span className="mt-1 flex flex-wrap items-center gap-2">
                                                {formBadge(ti, signal.form) ? (
                                                    <Badge variant="outline">{formBadge(ti, signal.form)!.label}</Badge>
                                                ) : null}
                                                {signal.multi_reporter === true ? (
                                                    <span className="text-xs text-gray-500">{ti('insider.multiReporter')}</span>
                                                ) : null}
                                                {secLink(signal.source_url) ? (
                                                    // Táctil móvil 44px (medido en prod 18-nov-2026: ~16px). Mismo
                                                    // patrón en el enlace SEC de la lista de filings de abajo.
                                                    // sm:min-h-0 devuelve el ritmo denso de escritorio.
                                                    <a
                                                        href={secLink(signal.source_url)!}
                                                        target="_blank"
                                                        rel="noopener noreferrer"
                                                        className="inline-flex min-h-11 items-center gap-1 text-xs text-teal-300 hover:text-teal-200 hover:underline sm:min-h-0"
                                                    >
                                                        {ti('insider.viewSecFiling')} <ExternalLink aria-hidden="true" className="h-3 w-3" />
                                                    </a>
                                                ) : null}
                                            </span>
                                        </TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>

                    </CardContent>
                </Card>
                    )}
                </>
            )}
            {initialTicker && initialFilings && initialFilings.status === 'ok' && initialFilings.filings.length > 0 ? (
                <Card>
                    {/* Senales y Filings repetian las mismas operaciones en la
                        misma pantalla (queja Nicolas, ASTS 2026-12-13): con
                        senales visibles, el detalle de filings queda plegado
                        a un toque; sin senales se abre, porque es lo unico
                        que hay que ensenar. */}
                    <details open={signals.length === 0}>
                    <summary className="flex min-h-11 cursor-pointer items-center px-5 py-4 text-lg font-semibold text-gray-100 sm:px-6">
                        {ti('insider.filings.title', { count: String(initialFilings.total ?? initialFilings.count) })}
                    </summary>
                    <CardContent className="pt-4">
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
                                                    {filing.form === 'PDMR' ? <span className="text-amber-300">{ti(tx.monetary_verification === 'inconsistent' ? 'insider.feed.monetaryInconsistent' : 'insider.feed.monetaryUnverified')}</span> : null}
                                                    <span className="tabular-nums text-gray-300">{ti('insider.shares', { n: f.formatNumber(tx.shares ?? null, { maximumFractionDigits: 0 }) })}</span>
                                                    {filing.form !== 'PDMR' && tx.price !== null && tx.price !== undefined ? (
                                                        <span className="tabular-nums text-gray-300">{moneyText(f, tx.price)}</span>
                                                    ) : null}
                                                    {filing.form !== 'PDMR' && tx.value !== null && tx.value !== undefined && !(tx.value === 0 && tx.code !== 'P' && tx.code !== 'S') ? (
                                                        <span className="tabular-nums text-gray-100">{moneyText(f, tx.value)}</span>
                                                    ) : null}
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
                    </CardContent>
                    </details>
                </Card>
            ) : null}
        </div>
    );
}
