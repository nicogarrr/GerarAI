'use client';

import { downloadBlob } from '@/lib/download-blob';
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { Download, FileDown, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { exportJournal, type ExportFormat } from '@/lib/actions/export.actions';
import { showErrorToast } from '@/lib/toast';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { useT } from '@/lib/i18n/client';

const YEAR_RANGE = 10;

/** CSV/JSON van por la acción de servidor (texto); XLSX/ZIP-CSV son binarios
 *  y bajan por el proxy /api/export/[year] (límite 25 MB, como el backend). */
type UiExportFormat = ExportFormat | 'xlsx' | 'zip';

/** CSV vacío: solo cabecera canónica (con o sin BOM), o ninguna fila. */
function isEmptyCsvExport(content: string): boolean {
    const lines = content.replace(/^\uFEFF/, '').split(/\r?\n/).filter((line) => line.trim() !== '');
    return lines.length === 0 || (lines.length === 1 && lines[0] === 'type,date,ticker,value1,value2,value3,value4,value5');
}

/**
 * El JSON también exporta caja, tesis, finanzas, fiscalidad y procedencia.
 * Un bloque nuevo se conserva si la respuesta tiene la forma del informe.
 * Un cuerpo sin esa forma no es ni un archivo descargable ni un año vacío.
 */
function classifyJsonExport(content: string, year: number): 'invalid' | 'empty' | 'data' {
    const isRecord = (value: unknown): value is Record<string, unknown> =>
        typeof value === 'object' && value !== null && !Array.isArray(value);
    try {
        const data: unknown = JSON.parse(content.replace(/^\uFEFF/, ''));
        if (!isRecord(data)) return 'invalid';
        const requiredLists = ['transactions', 'positions', 'plan_contributions', 'journal_entries'];
        if (data.year !== year || !requiredLists.every((key) => Array.isArray(data[key]))) return 'invalid';
        let empty = true;
        for (const [key, value] of Object.entries(data)) {
            switch (key) {
                case 'year':
                    break;
                case 'exported_at':
                case 'base_currency':
                    if (typeof value !== 'string') return 'invalid';
                    break;
                case 'transactions':
                case 'positions':
                case 'plan_contributions':
                case 'journal_entries':
                case 'cash_balances':
                case 'theses':
                case 'personal_finance_entries':
                    if (!Array.isArray(value)) return 'invalid';
                    if (value.length > 0) empty = false;
                    break;
                case 'personal_finance_settings':
                case 'tax':
                    if (value === null) break;
                    if (!isRecord(value)) return 'invalid';
                    empty = false;
                    break;
                case 'data_lineage': {
                    if (!isRecord(value)) return 'invalid';
                    const { export_guard_enforced: enforced, blocked_fields: blocked, attributions } = value;
                    if (('export_guard_enforced' in value && typeof enforced !== 'boolean')
                        || ('blocked_fields' in value && !Array.isArray(blocked))
                        || ('attributions' in value && !Array.isArray(attributions))) return 'invalid';
                    const emptyLineage = typeof enforced === 'boolean' && Array.isArray(blocked) && blocked.length === 0
                        && Array.isArray(attributions) && attributions.length === 0 && Object.keys(value).length === 3;
                    if (!emptyLineage) empty = false;
                    break;
                }
                default:
                    empty = false;
            }
        }
        return empty ? 'empty' : 'data';
    } catch {
        return 'invalid';
    }
}

export default function ExportView() {
    const t = useT();
    // El año civil depende del reloj del navegador: leerlo en el render hace
    // que el HTML del servidor y la hidratación difieran en la frontera de
    // año. Se arranca con un estado fijo (0 = todavía sin montar) y se fija
    // el año real tras hidratar (useSyncExternalStore, sin efecto con setState).
    const currentYear = useSyncExternalStore(
        () => () => {},
        () => new Date().getFullYear(),
        () => 0,
    );
    const [year, setYear] = useState(0);
    const [format, setFormat] = useState<UiExportFormat>('csv');
    const [loading, setLoading] = useState(false);
    // La respuesta puede llegar después de que el usuario elija otro año o
    // formato. La descarga conserva lo solicitado; el aviso y la vista previa
    // solo se pintan junto a la selección de ese mismo envío.
    const [feedback, setFeedback] = useState<{ year: number; format: UiExportFormat; preview: string | null } | null>(null);
    // Reintentar desde el toast debe exportar año/formato actuales, no los
    // del render que falló (el usuario pudo cambiarlos entre el fallo y Reintentar).
    const exportRef = useRef<() => Promise<void>>(async () => {});

    const selectedYear = year || currentYear;
    const selectedFeedback = feedback?.year === selectedYear && feedback.format === format ? feedback : null;
    const preview = selectedFeedback?.preview ?? null;
    const years = currentYear === 0
        ? []
        : Array.from({ length: YEAR_RANGE + 1 }, (_, index) => currentYear - index);

    const handleExport = async () => {
        // El Reintentar del toast puede llegar con una exportación en curso.
        if (loading) return;
        setLoading(true);
        setFeedback(null);
        try {
            if (format === 'xlsx' || format === 'zip') {
                const response = await fetch(
                    `/api/export/${selectedYear}?format=${format}`,
                    { signal: AbortSignal.timeout(60_000) },
                );
                if (!response.ok) {
                    // Error visible con el detalle del servidor (p. ej. el
                    // límite de filas/MB del 413), nunca descarga parcial.
                    const body: unknown = await response.json().catch(() => null);
                    const detail = (body as { detail?: unknown } | null)?.detail;
                    throw new Error(
                        typeof detail === 'string' && detail
                            ? detail
                            : t('export.journal.spreadsheetError'),
                    );
                }
                const filename = `gerarai-export-${selectedYear}.${format}`;
                downloadBlob(filename, await response.blob());
                toast.success(t('export.journal.success', { filename }));
                return;
            }
            const result = await exportJournal(selectedYear, format);
            const state = format === 'json' ? classifyJsonExport(result.content, selectedYear)
                : isEmptyCsvExport(result.content) ? 'empty' : 'data';
            if (state === 'invalid') throw new Error(t('errors.friendly.unexpected'));
            if (state === 'empty') {
                setFeedback({ year: selectedYear, format, preview: null });
                return;
            }
            const blob = new Blob([result.content], { type: result.contentType });
            downloadBlob(result.filename, blob);

            setFeedback({ year: selectedYear, format, preview: result.content.slice(0, 2000) });
            toast.success(t('export.journal.success', { filename: result.filename }));
        } catch (error) {
            showErrorToast(error, { onRetry: () => void exportRef.current() });
        } finally {
            setLoading(false);
        }
    };
    useEffect(() => {
        exportRef.current = handleExport;
    });

    return (
        <Card>
            <CardHeader className="border-b border-gray-700/50 pb-4">
                <div className="flex items-center gap-3">
                    <FileDown className="h-5 w-5 text-teal-400" />
                    <div>
                        <CardTitle as="h2" className="text-lg font-semibold text-gray-100">{t('export.journal.title')}</CardTitle>
                        <CardDescription className="mt-0.5 text-sm text-gray-500">
                            {t('export.journal.description')}
                        </CardDescription>
                    </div>
                </div>
            </CardHeader>
            <CardContent className="pt-4">
                <div className="grid gap-4 sm:grid-cols-2 lg:max-w-2xl">
                    <div className="space-y-2">
                        <Label htmlFor="export-year" className="text-gray-300">{t('export.journal.yearLabel')}</Label>
                        <Select value={String(selectedYear)} onValueChange={(value) => { setYear(Number(value)); setFeedback(null); }}>
                            <SelectTrigger id="export-year" className="border-gray-700/80 bg-surface-2 tabular-nums text-gray-100">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent className="border-gray-700/70 bg-surface-2">
                                {years.map((item) => (
                                    <SelectItem key={item} value={String(item)} className="tabular-nums text-gray-200">
                                        {item}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </div>

                    <div className="space-y-2">
                        <Label htmlFor="export-format" className="text-gray-300">{t('export.journal.formatLabel')}</Label>
                        <Select value={format} onValueChange={(value) => { setFormat(value as UiExportFormat); setFeedback(null); }}>
                            <SelectTrigger id="export-format" className="border-gray-700/80 bg-surface-2 text-gray-100">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent className="border-gray-700/70 bg-surface-2">
                                <SelectItem value="xlsx" className="text-gray-200">{t('export.journal.formatXlsx')}</SelectItem>
                                <SelectItem value="zip" className="text-gray-200">{t('export.journal.formatZipCsv')}</SelectItem>
                                <SelectItem value="csv" className="text-gray-200">{t('export.journal.formatCsv')}</SelectItem>
                                <SelectItem value="json" className="text-gray-200">{t('export.journal.formatJson')}</SelectItem>
                            </SelectContent>
                        </Select>
                    </div>
                </div>

                <Button
                    onClick={handleExport}
                    disabled={loading}
                    className="mt-6 gap-2"
                >
                    {loading ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                        <Download className="h-4 w-4" />
                    )}
                    {loading ? t('export.journal.exporting') : t('export.journal.exportCta')}
                </Button>

                {selectedFeedback !== null && selectedFeedback.preview === null && (
                    <p role="status" className="mt-4 max-w-md text-sm text-gray-400">
                        {t('export.journal.emptyYear', { year: selectedFeedback.year })}
                    </p>
                )}

                {preview !== null && (
                    <div className="mt-6">
                        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">{t('export.journal.preview')}</p>
                        <pre className="max-h-64 overflow-auto rounded-lg border border-gray-700/60 bg-surface-2/60 p-3 text-xs tabular-nums text-gray-400">
                            {preview}
                            {preview.length >= 2000 ? '\n…' : ''}
                        </pre>
                    </div>
                )}
            </CardContent>
        </Card>
    );
}