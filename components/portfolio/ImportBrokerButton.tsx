'use client';

import { useMemo, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { FileSpreadsheet, Loader2, ShieldCheck, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { commitBrokerImport, previewBrokerImport, previewPortableImport } from '@/lib/actions/broker-import.actions';
import { useFormat, useT } from '@/lib/i18n/client';
import { useOpenFromQuery } from '@/hooks/useOpenFromQuery';
import { OPEN_IMPORT_DIALOG_PARAM } from '@/lib/portfolio/add-dialog-link';
import { lazyToast as toast } from '@/lib/lazy-toast';
import {
    BROKER_ACCEPT,
    brokerFileProblem,
    brokerLabel,
    summarizeBrokerPreview,
    summaryFromReconciliation,
    type BrokerPreview,
    type BrokerPreviewIssue,
} from '@/lib/portfolio/broker-import';

const MAX_ISSUES_SHOWN = 100;

/**
 * Importar extracto de bróker (Trade Republic, DEGIRO, MyInvestor/Inversis,
 * XTB, IBKR Activity): vista previa con conciliación —posiciones y caja de
 * las patas, avisos y errores— antes de confirmar. Hasta ahora los parsers
 * existían en el backend sin ninguna vía en la UI para subir el fichero.
 */
export default function ImportBrokerButton() {
    const ti = useT();
    const f = useFormat();
    const router = useRouter();
    const [open, setOpen] = useState(false);
    const [busy, setBusy] = useState<'preview' | 'commit' | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [preview, setPreview] = useState<BrokerPreview | null>(null);
    const [filename, setFilename] = useState('');
    const lock = useRef(false);
    // Enlace directo «/portfolio?importar=1» (Primeros pasos y tarjeta vacía
    // de Inicio): abre el importador al llegar. El botón se pinta dos veces
    // en Cartera; el consumo único de useOpenFromQuery abre solo un diálogo.
    useOpenFromQuery(() => setOpen(true), OPEN_IMPORT_DIALOG_PARAM);
    const fileInput = useRef<HTMLInputElement>(null);

    const summary = useMemo(
        () => (preview
            ? preview.reconciliation
                ? summaryFromReconciliation(preview.reconciliation)
                : summarizeBrokerPreview(preview.preview_items)
            : null),
        [preview],
    );
    const label = preview ? brokerLabel(preview.detected_columns) : null;

    async function run(kind: 'preview' | 'commit', action: () => Promise<void>) {
        if (lock.current) return;
        lock.current = true;
        setBusy(kind);
        setError(null);
        try {
            await action();
        } catch (e) {
            setError(e instanceof Error && e.message ? e.message : ti('portfolio.importBroker.errorGeneric'));
        } finally {
            lock.current = false;
            setBusy(null);
        }
    }

    function clearPreview() {
        setPreview(null);
        setFilename('');
    }

    async function selectFile(file: File) {
        if (lock.current) return;
        // Al elegir otro fichero, la vista anterior deja de poder confirmarse,
        // incluso si el nuevo no se puede leer.
        clearPreview();
        const problem = brokerFileProblem(file);
        if (problem) {
            setError(ti(
                problem === 'empty'
                    ? 'portfolio.importBroker.fileEmpty'
                    : problem === 'tooBig'
                      ? 'portfolio.importBroker.fileTooBig'
                      : 'portfolio.importBroker.fileExtension',
            ));
            return;
        }
        await run('preview', async () => {
            const formData = new FormData();
            formData.set('file', file);
            setPreview(await (/\.json$/i.test(file.name) ? previewPortableImport(formData) : previewBrokerImport(formData)));
            setFilename(file.name);
        });
    }

    async function confirm() {
        if (!preview || preview.preview_items.length === 0) return;
        await run('commit', async () => {
            const result = await commitBrokerImport(preview.preview_items, filename);
            if (result.partial) {
                // Fallo a mitad entre lotes: lo importado queda dentro y la
                // vista previa sigue abierta para reintentar (reimportar lo
                // ya registrado es no-op, se cuenta como duplicado).
                setError(ti('portfolio.importBroker.partialImport', {
                    imported: result.imported_count,
                    duplicates: result.duplicates_skipped,
                    failed: result.failed_legs,
                }));
                router.refresh();
                return;
            }
            toast.success(
                result.imported_count === 0
                    ? ti('portfolio.importBroker.nothingImported', { duplicates: result.duplicates_skipped })
                    : result.duplicates_skipped > 0
                      ? ti('portfolio.importBroker.importedWithDuplicates', {
                            imported: result.imported_count,
                            duplicates: result.duplicates_skipped,
                        })
                      : ti('portfolio.importBroker.imported', { imported: result.imported_count }),
            );
            setOpen(false);
            setPreview(null);
            router.refresh();
        });
    }

    function issueList(title: string, issues: BrokerPreviewIssue[], tone: string) {
        if (issues.length === 0) return null;
        return (
            <section className="mt-4" aria-label={title}>
                <h3 className={`text-sm font-semibold ${tone}`}>{title}</h3>
                <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto text-xs leading-relaxed text-gray-300">
                    {issues.slice(0, MAX_ISSUES_SHOWN).map((issue, i) => (
                        <li key={`${issue.row_number}-${issue.field}-${i}`} className="break-words">
                            {issue.row_number > 0 && (
                                <span className="text-gray-500">
                                    {ti('portfolio.importBroker.rowLabel', { row: issue.row_number })} ·{' '}
                                </span>
                            )}
                            {issue.message}
                        </li>
                    ))}
                    {issues.length > MAX_ISSUES_SHOWN && (
                        <li className="text-gray-500">
                            {ti('portfolio.importBroker.moreIssues', { count: issues.length - MAX_ISSUES_SHOWN })}
                        </li>
                    )}
                </ul>
            </section>
        );
    }

    return (
        <Dialog
            open={open}
            onOpenChange={(next) => {
                if (busy) return;
                setOpen(next);
                if (!next) {
                    setPreview(null);
                    setError(null);
                }
            }}
        >
            <DialogTrigger asChild>
                <Button variant="outline" size="sm" className="min-h-11 border-gray-600 text-gray-200 sm:min-h-8">
                    <FileSpreadsheet className="mr-2 h-4 w-4" aria-hidden="true" />
                    {ti('portfolio.importBroker.cta')}
                </Button>
            </DialogTrigger>
            <DialogContent
                className="flex max-h-[90dvh] flex-col gap-0 overflow-hidden border-gray-700 bg-gray-900 p-0 text-gray-100 [&>button]:z-20 sm:max-w-xl"
                showCloseButton={!busy}
            >
                <DialogHeader className="shrink-0 border-b border-gray-800 px-5 pb-4 pt-5 text-left sm:px-6">
                    <div className="mb-1 flex items-center gap-2 text-xs font-medium text-emerald-300">
                        <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                        {ti('portfolio.importBroker.chooseHint')}
                    </div>
                    <DialogTitle className="pr-6 text-xl leading-tight">
                        {ti('portfolio.importBroker.title')}
                    </DialogTitle>
                    <DialogDescription className="text-gray-400">
                        {ti('portfolio.importBroker.description')}
                    </DialogDescription>
                </DialogHeader>
                <div className="min-h-0 overflow-y-auto px-5 py-5 sm:px-6">
                    <input
                        ref={fileInput}
                        tabIndex={-1}
                        aria-hidden="true"
                        type="file"
                        accept={BROKER_ACCEPT}
                        disabled={busy !== null}
                        className="sr-only"
                        onChange={(e) => {
                            const file = e.target.files?.[0];
                            e.target.value = '';
                            if (file) void selectFile(file);
                        }}
                    />
                    {!preview ? (
                        <button
                            type="button"
                            disabled={busy !== null}
                            onClick={() => fileInput.current?.click()}
                            className="flex min-h-48 w-full flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-gray-600 bg-gray-800/40 px-5 py-6 text-center transition-colors hover:border-emerald-400/60 hover:bg-gray-800 focus-visible:outline-2 focus-visible:outline-emerald-400 disabled:opacity-50"
                        >
                            <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-400/10 text-emerald-300">
                                <Upload className="h-6 w-6" aria-hidden="true" />
                            </span>
                            <span className="font-semibold">{ti('portfolio.importBroker.chooseCta')}</span>
                            <span className="text-xs text-gray-500">{ti('portfolio.importBroker.chooseFormats')}</span>
                        </button>
                    ) : (
                        <>
                            <div className="flex items-center justify-between gap-3">
                                <p className="min-w-0 text-sm text-gray-300">
                                    <span className="block truncate font-medium">{filename}</span>
                                    <span className="text-xs text-gray-500">
                                        {label
                                            ? ti('portfolio.importBroker.detected', { broker: label })
                                            : ti('portfolio.importBroker.detectedGeneric')}
                                    </span>
                                </p>
                                <Button
                                    variant="ghost"
                                    size="sm"
                                    className="min-h-11 shrink-0"
                                    disabled={busy !== null}
                                    onClick={() => {
                                        clearPreview();
                                        setError(null);
                                        fileInput.current?.click();
                                    }}
                                >
                                    {ti('portfolio.importBroker.changeFile')}
                                </Button>
                            </div>
                            <p className="mt-3 text-sm text-gray-300" role="status">
                                {ti('portfolio.importBroker.summary', {
                                    legs: preview.preview_items.length,
                                    rows: preview.total_rows,
                                    invalid: preview.invalid_rows_count,
                                })}
                                {summary?.dateFrom && summary.dateTo && (
                                    <>
                                        {' · '}
                                        {ti('portfolio.importBroker.dateRange', {
                                            from: summary.dateFrom,
                                            to: summary.dateTo,
                                        })}
                                    </>
                                )}
                            </p>
                            <section className="mt-4" aria-label={ti('portfolio.importBroker.positionsTitle')}>
                                <h3 className="text-sm font-semibold text-gray-100">
                                    {ti('portfolio.importBroker.positionsTitle')}
                                </h3>
                                {summary && summary.positions.length > 0 ? (
                                    <ul className="mt-2 divide-y divide-gray-800 rounded-xl border border-gray-800 text-sm">
                                        {summary.positions.map((pos) => (
                                            <li
                                                key={`${pos.ticker}|${pos.currency}`}
                                                className="flex items-center justify-between gap-3 px-4 py-2"
                                            >
                                                <span className="min-w-0 truncate font-medium">{pos.ticker}</span>
                                                <span className="shrink-0 tabular-nums text-gray-300">
                                                    {ti('portfolio.importBroker.sharesDelta', {
                                                        quantity: `${pos.quantityDelta > 0 ? '+' : ''}${f.formatNumber(pos.quantityDelta, { maximumFractionDigits: 6 })}`,
                                                    })}
                                                </span>
                                            </li>
                                        ))}
                                    </ul>
                                ) : (
                                    <p className="mt-2 text-sm text-gray-400">
                                        {ti('portfolio.importBroker.noPositions')}
                                    </p>
                                )}
                            </section>
                            {summary && summary.cash.length > 0 && (
                                <section className="mt-4" aria-label={ti('portfolio.importBroker.cashTitle')}>
                                    <h3 className="text-sm font-semibold text-gray-100">
                                        {ti('portfolio.importBroker.cashTitle')}
                                    </h3>
                                    <ul className="mt-2 space-y-1 text-sm tabular-nums text-gray-300">
                                        {summary.cash.map((cash) => (
                                            <li key={cash.currency} className="flex justify-between gap-3">
                                                <span>{cash.currency}</span>
                                                <span>{f.formatMoney(cash.amount, cash.currency)}</span>
                                            </li>
                                        ))}
                                    </ul>
                                    <p className="mt-2 text-xs leading-relaxed text-gray-500">
                                        {ti('portfolio.importBroker.cashNote')}
                                    </p>
                                </section>
                            )}
                            {summary && summary.statementCash.length > 0 && (
                                <section className="mt-4" aria-label={ti('portfolio.importBroker.statementCashTitle')}>
                                    <h3 className="text-sm font-semibold text-gray-100">
                                        {ti('portfolio.importBroker.statementCashTitle')}
                                    </h3>
                                    <ul className="mt-2 space-y-1 text-sm tabular-nums text-gray-300">
                                        {summary.statementCash.map((cash, index) => (
                                            // Norma 43 puede traer varias cuentas en la misma divisa.
                                            <li key={`${cash.currency}|${cash.asOf ?? ''}|${index}`} className="flex justify-between gap-3">
                                                <span>
                                                    {cash.currency}
                                                    {cash.asOf && (
                                                        <span className="text-xs text-gray-500">
                                                            {' · '}{ti('portfolio.importBroker.statementCashAsOf', { date: cash.asOf })}
                                                        </span>
                                                    )}
                                                </span>
                                                <span>{f.formatMoney(cash.amount, cash.currency)}</span>
                                            </li>
                                        ))}
                                    </ul>
                                    <p className="mt-2 text-xs leading-relaxed text-gray-500">
                                        {ti('portfolio.importBroker.statementCashNote')}
                                    </p>
                                </section>
                            )}
                            {issueList(
                                ti('portfolio.importBroker.errorsTitle', { count: preview.errors.length }),
                                preview.errors,
                                'text-red-300',
                            )}
                            {issueList(
                                ti('portfolio.importBroker.warningsTitle', { count: preview.warnings.length }),
                                preview.warnings,
                                'text-gray-300',
                            )}
                        </>
                    )}
                    {busy && (
                        <p role="status" className="mt-4 flex items-center gap-2 text-sm">
                            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                            {ti(busy === 'preview' ? 'portfolio.importBroker.busyPreview' : 'portfolio.importBroker.busyCommit')}
                        </p>
                    )}
                    {error && (
                        <p role="alert" className="mt-4 rounded border border-red-700 p-3 text-sm text-red-200">
                            {error}
                        </p>
                    )}
                </div>
                {preview && (
                    <div className="grid shrink-0 gap-2 border-t border-gray-800 bg-gray-900 px-5 py-4 sm:px-6">
                        <Button
                            className="min-h-11 w-full bg-emerald-400 text-gray-950 hover:bg-emerald-300"
                            disabled={busy !== null || preview.preview_items.length === 0}
                            onClick={() => void confirm()}
                        >
                            {ti('portfolio.importBroker.confirmCta', { count: preview.preview_items.length })}
                        </Button>
                        <Button
                            variant="ghost"
                            className="min-h-11"
                            disabled={busy !== null}
                            onClick={() => setOpen(false)}
                        >
                            {ti('portfolio.importBroker.cancel')}
                        </Button>
                    </div>
                )}
            </DialogContent>
        </Dialog>
    );
}
