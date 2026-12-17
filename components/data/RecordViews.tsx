'use client';

import { useState, type ReactNode } from 'react';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/empty-state';
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Inbox, Loader2, RefreshCw } from 'lucide-react';
import { showErrorToast } from '@/lib/toast';
import { useLocale, useT } from '@/lib/i18n/client';
import { DEFAULT_LOCALE, intlLocale, type Locale } from '@/lib/i18n/locale';
import { t, type TranslationKey } from '@/lib/i18n/t';

// Fallback es para llamadas antiguas sin traductor (helpers puros); los
// componentes pasan su ti del idioma activo.
const esT: TranslateFn = t;
import { ownKey } from '@/lib/i18n/own-key';
import type { TranslateFn } from '@/lib/i18n/translate';
import { Pager } from '@/components/research/Pager';
import { formatRecordCellNumber, formatRecordCellText, normalizeVisibleFormat } from '@/lib/format';
import { useViewportDedup } from '@/components/ui/viewport-dedup';

export type DataRecord = Record<string, unknown>;

/** Máximos de legibilidad para un valor compuesto dentro de una celda. */
const MAX_VALUE_ITEMS = 6;
const MAX_VALUE_CHARS = 400;

/** Claves técnicas conocidas: en español, nunca el código crudo en mayúsculas
 * por el CSS («COMPUTED AT»). Desconocida -> humanizada sin inventar. */
const KEY_LABEL_KEYS: Record<string, TranslationKey> = {
    computed_at: 'data.recordKeys.computed_at',
    data_as_of: 'data.recordKeys.data_as_of',
    as_of: 'data.recordKeys.as_of',
    fetched_at: 'data.recordKeys.fetched_at',
    created_at: 'data.recordKeys.created_at',
    updated_at: 'data.recordKeys.updated_at',
    provenance: 'data.recordKeys.provenance',
    market_cap: 'data.recordKeys.market_cap',
    enterprise_value: 'data.recordKeys.enterprise_value',
    free_cash_flow: 'data.recordKeys.free_cash_flow',
    dividend_yield: 'data.recordKeys.dividend_yield',
    payout_ratio: 'data.recordKeys.payout_ratio',
    revenue: 'data.recordKeys.revenue',
    net_income: 'data.recordKeys.net_income',
    total_debt: 'data.recordKeys.total_debt',
    cash: 'data.recordKeys.cash',
    shares_outstanding: 'data.recordKeys.shares_outstanding',
    price: 'data.recordKeys.price',
    currency: 'data.recordKeys.currency',
    source: 'data.recordKeys.source',
    status: 'data.recordKeys.status',
};

/** `target_pct` -> `target pct`: la clave interna no se muestra como snake_case. */
function humanizeKey(key: string, ti: TranslateFn = esT): string {
    const labelKey = ownKey(KEY_LABEL_KEYS, key);
    return labelKey ? ti(labelKey) : key.replaceAll('_', ' ').trim();
}

/** Legacy display path: some callers use this output in identity keys. */
function formatRecordNumber(value: number, locale: Locale | undefined): string {
    if (locale !== undefined) return formatRecordCellNumber(value, locale);
    if (!Number.isFinite(value)) return '—';
    return new Intl.NumberFormat('es-ES', {
        useGrouping: 'always',
        maximumFractionDigits: 4,
    }).format(value);
}

function formatRecordText(value: string, locale: Locale | undefined): string {
    return locale === undefined ? normalizeVisibleFormat(value) : formatRecordCellText(value, locale);
}

function opaqueRecordField(key: string): boolean {
    const words = key.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase().split(/[^a-z0-9]+/);
    return words.some((word) => /^(?:id|ids|identifier|accession|key|code|symbol|ticker|isin|cusip|cik|url|uri|href|link|label|title|description|text|message|detail|note|version)$/.test(word));
}

function displayedRecordValue(value: unknown, key: string, ti: TranslateFn, locale: Locale): string {
    return typeof value === 'string' && opaqueRecordField(key) ? value : formatRecordValue(value, ti, locale);
}

/**
 * Resumen legible de un array u objeto.
 *
 * Antes caía en `JSON.stringify` y se volcaba dentro de una celda con
 * `line-clamp`: un bloque de código truncado, con claves internas en crudo y
 * sin nada que se pudiera leer. Ahora se declara como lista de
 * «clave: valor», y lo que no cabe se cuenta («+N más») en vez de desaparecer
 * sin aviso. La profundidad está acotada: un anidamiento más profundo que
 * `depth` se marca como tal, no se serializa.
 */
/** «+N más» / «+N more»: sin traductor (llamadas antiguas) se mantiene el español. */
function moreItems(count: number, ti: TranslateFn = esT): string {
    return ti('data.moreItems', { count });
}

function describeValue(value: unknown, depth: number, ti: TranslateFn, locale: Locale | undefined): string {
    if (value === null || value === undefined) return '—';
    if (typeof value === 'boolean') return value ? ti('data.yes') : ti('data.no');
    if (typeof value === 'number') return formatRecordNumber(value, locale);
    if (typeof value === 'string') return formatRecordText(value, locale);
    if (value instanceof Date) return value.toISOString();
    if (depth <= 0) return Array.isArray(value) ? `[${value.length}]` : '{…}';
    if (Array.isArray(value)) {
        if (value.length === 0) return '—';
        const shown = value.slice(0, MAX_VALUE_ITEMS).map((item) => describeValue(item, depth - 1, ti, locale));
        const rest = value.length - shown.length;
        return `${shown.join(' · ')}${rest > 0 ? ` · ${moreItems(rest, ti)}` : ''}`;
    }
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return '—';
    const shown = entries
        .slice(0, MAX_VALUE_ITEMS)
        .map(([key, item]) => `${humanizeKey(key, ti)}: ${
            locale !== undefined && typeof item === 'string' && opaqueRecordField(key) ? item : describeValue(item, depth - 1, ti, locale)
        }`);
    const rest = entries.length - shown.length;
    return `${shown.join(' · ')}${rest > 0 ? ` · ${moreItems(rest, ti)}` : ''}`;
}

/** Convierte cualquier valor a texto plano legible en tabla/cards */
export function formatRecordValue(value: unknown, ti: TranslateFn = esT, locale?: Locale): string {
    if (value === null || value === undefined) return '—';
    if (typeof value === 'boolean') return value ? ti('data.yes') : ti('data.no');
    if (typeof value === 'object') {
        const text = describeValue(value, 2, ti, locale);
        return text.length > MAX_VALUE_CHARS ? `${text.slice(0, MAX_VALUE_CHARS - 1)}…` : text;
    }
    if (typeof value === 'number') return formatRecordNumber(value, locale);
    const timestamp = locale === undefined ? /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/
        : /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})$/;
    if (typeof value === 'string' && timestamp.test(value)) {
        const date = new Date(value);
        if (!Number.isNaN(date.getTime())) {
            return new Intl.DateTimeFormat(intlLocale(locale ?? DEFAULT_LOCALE), {
                day: 'numeric', month: 'short', year: 'numeric',
                hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
                timeZone: 'Europe/Madrid',
            }).format(date).replace(/\u00a0|\u202f/g, ' ');
        }
    }
    return formatRecordText(String(value), locale);
}

/** Normaliza un array de respuestas a DataRecord[] (los primitivos se envuelven) */
export function toRecords(data: unknown[]): DataRecord[] {
    return data.map((item) => (
        item !== null && typeof item === 'object' && !Array.isArray(item)
            ? item as DataRecord
            : { value: item }
    ));
}

/**
 * Nº máximo de columnas de la tabla. El ancho lo resuelve CSS: por debajo de
 * `md` la tabla no se muestra y solo se ven las cards, así que medir el viewport
 * en JS solo añadiría un reflow después de hidratar. El tope protege el caso de
 * `md` con 6 columnas + "Acciones", que es lo que hace scrollear el contenedor.
 */
const COLUMNS_WIDE = 6;

/**
 * Selecciona columnas legibles: claves planas (sin objetos anidados), con
 * preferencia explícita. `max` acota solo las columnas *inferidas* — si quien
 * llama pasa `preferred`, esas son las que quiere ver y no se recortan.
 */
export function pickColumns(records: DataRecord[], preferred?: string[], max: number = COLUMNS_WIDE): string[] {
    if (preferred && preferred.length > 0) return preferred;
    const keys: string[] = [];
    const limit = Math.max(1, max);
    for (const record of records.slice(0, 3)) {
        for (const key of Object.keys(record)) {
            if (keys.includes(key)) continue;
            const value = record[key];
            if (value !== null && typeof value === 'object') continue;
            keys.push(key);
        }
        if (keys.length >= limit) break;
    }
    return keys;
}

/** Construye el href a /research/[ticker] desde la clave `ticker` del registro (o null si no hay).
 *  Los enlaces de celda llevan 44x44 reales bajo md (max-md:min-h/w-11): medido
 *  a 375 px (29-nov-2026) la caja con pseudo-inset quedaba en ~20x34 px («V»).
 *  En md+ se mantiene el pseudo-inset y el ritmo denso de la tabla. */
export function researchHrefFor(record: DataRecord, key = 'ticker'): string | null {
    const value = record[key];
    if (typeof value !== 'string' || !value.trim()) return null;
    return `/research/${encodeURIComponent(value.trim().toUpperCase())}`;
}

/**
 * Sustituye campos de una fila ya pintada. Se entrega a `rowActions` para que
 * una mutación (Aplicar, archivar...) se refleje en la fila sin esperar a un
 * refresco manual: el parche debe traer la respuesta del backend, nunca un
 * estado local inventado.
 */
export type ReplaceRecord = (patch: DataRecord) => void;

export interface RecordListProps {
    title: string;
    /**
     * Nivel del título de la tarjeta. Por defecto h3 (tarjeta dentro de una
     * sección); una pantalla que la pinta justo bajo su h1 pasa "h2" para no
     * saltarse un nivel (axe heading-order, visto en /taxes con Lighthouse).
     */
    titleAs?: 'h2' | 'h3';
    description?: string;
    icon?: ReactNode;
    /** Oculta título, descripción e icono (la página ya los muestra): queda solo «Refrescar». El título sigue como texto accesible. */
    hideTitle?: boolean;
    /** Datos iniciales recibidos desde el servidor */
    records: DataRecord[];
    /** Server action que devuelve el listado (para refresco client-side) */
    fetchRecords?: () => Promise<unknown[]>;
    /** Columnas explícitas; si se omite se infieren de los datos */
    columns?: string[];
    emptyMessage?: string;
    /** CTA del estado vacío (primer paso: crear, importar, ir a...) */
    emptyAction?: ReactNode;
    /**
     * Acciones por fila (botón Aplicar, eliminar, etc.). El tercer argumento
     * sustituye campos de esa fila en el estado del listado, para que la acción
     * se vea aplicada sin un refresco manual.
     */
    rowActions?: (record: DataRecord, index: number, replace: ReplaceRecord) => ReactNode;
    /** Columnas cuyo valor se renderiza como enlace (p.ej. ticker -> /research/[ticker]) */
    linkColumns?: Record<string, (record: DataRecord, index: number) => string | null | undefined>;
    /** Formateadores por columna (p. ej. importes con la divisa de la fila). */
    formatColumns?: Record<string, (value: unknown, record: DataRecord) => string>;
    /** Etiquetas de cabecera por columna; las no mapeadas muestran la clave cruda (nunca se ocultan) */
    columnLabels?: Record<string, string>;
    footer?: ReactNode;
    /**
     * Filas por página. Sin esta prop la lista se pinta entera (una sola
     * página): con cientos de filas el scroll móvil era interminable. Con
     * paginador arriba y abajo, como manda la regla de listas largas.
     */
    pageSize?: number;
    /** Etiqueta singular del paginador («registros» por defecto). */
    paginationLabel?: string;
}

export function RecordList({
    title,
    titleAs,
    description,
    icon,
    hideTitle = false,
    records: initialRecords,
    fetchRecords,
    columns,
    emptyMessage,
    emptyAction,
    rowActions,
    linkColumns,
    formatColumns,
    columnLabels,
    footer,
    pageSize,
    paginationLabel,
}: RecordListProps) {
    const ti = useT();
    const locale = useLocale();
    const resolvedEmptyMessage = emptyMessage ?? ti('data.emptyDefault');
    const resolvedPaginationLabel = paginationLabel ?? ti('data.records');
    const [records, setRecords] = useState<DataRecord[]>(initialRecords);
    const [loading, setLoading] = useState(false);

    const refresh = async () => {
        if (!fetchRecords) return;
        setLoading(true);
        try {
            const data = await fetchRecords();
            setRecords(toRecords(data));
        } catch (error) {
            showErrorToast(error, { onRetry: refresh });
        } finally {
            setLoading(false);
        }
    };

    // La página se acota a las filas visibles; los índices que reciben
    // `rowActions` y `replaceRecord` siguen siendo los de la lista completa,
    // o un «Aplicar» en página 2 parchearía la fila equivocada.
    const [page, setPage] = useState(1);
    const viewport = useViewportDedup('(min-width: 768px)');
    const pages = pageSize ? Math.max(1, Math.ceil(records.length / pageSize)) : 1;
    const currentPage = Math.min(page, pages);
    const pageStart = pageSize ? (currentPage - 1) * pageSize : 0;
    const visibleRecords = pageSize ? records.slice(pageStart, pageStart + pageSize) : records;
    const pager = pages > 1 ? (
        <Pager label={resolvedPaginationLabel} onPage={setPage} page={currentPage} pages={pages} total={records.length} />
    ) : null;

    const visibleColumns = pickColumns(records, columns);
    const cellText = (record: DataRecord, column: string) => {
        const format = formatColumns?.[column];
        return format ? format(record[column], record) : displayedRecordValue(record[column], column, ti, locale);
    };
    const cellHref = (record: DataRecord, index: number, column: string) =>
        linkColumns?.[column]?.(record, index) ?? null;
    // El parche se aplica sobre la fila por posición: la lista solo cambia
    // aquí (mutación) o en `refresh` (recarga completa), nunca por props.
    const replaceRecord = (index: number): ReplaceRecord => (patch) =>
        setRecords((current) => current.map((row, position) => (position === index ? { ...row, ...patch } : row)));

    return (
        <Card className="rounded-xl border-gray-700/60">
            <CardHeader className={`flex flex-col gap-3 border-b border-gray-700/50 pb-4 sm:flex-row sm:items-center sm:justify-between sm:space-y-0${hideTitle ? ' items-end' : ''}`}>
                {hideTitle ? (
                    <CardTitle as={titleAs} className="sr-only">{title}</CardTitle>
                ) : (
                    <div className="flex items-center gap-3">
                        {icon}
                        <div>
                            <CardTitle as={titleAs} className="text-lg font-semibold text-gray-100">{title}</CardTitle>
                            {description && <CardDescription className="mt-0.5 text-sm text-gray-500">{description}</CardDescription>}
                        </div>
                    </div>
                )}
                {fetchRecords ? <Button
                    variant="ghost"
                    size="sm"
                    onClick={refresh}
                    disabled={loading}
                    className="gap-2 text-gray-400 hover:text-teal-400"
                >
                    <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} aria-hidden="true" />
                    {ti('data.refresh')}
                </Button> : null}
            </CardHeader>
            <CardContent className="pt-4">
                {loading && records.length === 0 ? (
                    <div className="flex items-center justify-center py-10 text-gray-500">
                        <Loader2 className="mr-2 h-5 w-5 animate-spin" aria-hidden="true" /> {ti('common.states.loading')}
                    </div>
                ) : records.length === 0 ? (
                    <EmptyState action={emptyAction} icon={Inbox} title={resolvedEmptyMessage} />
                ) : visibleColumns.length === 0 ? (
                    <div className="space-y-2">
                        {records.map((record, index) => (
                            <pre key={index} className="overflow-x-auto rounded border border-gray-700/50 bg-surface-0/50 p-3 text-xs text-gray-400">
                                {JSON.stringify(record, null, 2)}
                            </pre>
                        ))}
                    </div>
                ) : (
                    <>
                        {pager}
                        {/* Escritorio: tabla completa, con la region de scroll enfocada por teclado.
                            SSR/primera pintada: ambos arboles (sin flash); tras montar solo el del
                            viewport activo (scorecard v1, hallazgo 4). El oculto por CSS no se monta. */}
                        {viewport !== 'mobile' ? (
                        <div className="hidden overflow-x-auto md:block">
                            <Table regionLabel={title}>
                                <TableCaption className="sr-only">{title}</TableCaption>
                                <TableHeader>
                                    <TableRow className="border-gray-700 hover:bg-transparent">
                                        {visibleColumns.map((column) => (
                                            <TableHead key={column} className="text-xs font-semibold uppercase text-gray-500">
                                                {columnLabels?.[column] ?? humanizeKey(column, ti)}
                                            </TableHead>
                                        ))}
                                        {rowActions && <TableHead className="text-right text-xs font-semibold uppercase text-gray-500">{ti('data.actions')}</TableHead>}
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {visibleRecords.map((record, localIndex) => {
                                        const index = pageStart + localIndex;
                                        return (
                                        <TableRow key={index} className="border-gray-700/50">
                                            {visibleColumns.map((column) => {
                                                const href = cellHref(record, index, column);
                                                return (
                                                    <TableCell key={column} className="text-sm text-gray-300">
                                                        {href ? (
                                                            <Link
                                                                href={href}
                                                                className="relative inline-flex items-center font-mono font-semibold text-teal-300 before:absolute before:-inset-x-1.5 before:-inset-y-2 before:content-[''] hover:text-teal-200 hover:underline max-md:min-h-11 max-md:min-w-11 max-md:justify-center max-md:before:content-none"
                                                            >
                                                                {cellText(record, column)}
                                                            </Link>
                                                        ) : (
                                                            <span className="line-clamp-3">{cellText(record, column)}</span>
                                                        )}
                                                    </TableCell>
                                                );
                                            })}
                                            {rowActions && (
                                                <TableCell className="text-right">
                                                    {rowActions(record, index, replaceRecord(index))}
                                                </TableCell>
                                            )}
                                        </TableRow>
                                        );
                                    })}
                                </TableBody>
                            </Table>
                        </div>
                        ) : null}
                        {/* Móvil: cards equivalentes, sin scroll horizontal */}
                        {viewport !== 'desktop' ? (
                        <ul className="space-y-3 md:hidden">
                            {visibleRecords.map((record, localIndex) => {
                                const index = pageStart + localIndex;
                                return (
                                <li className="min-w-0 rounded-xl border border-gray-700/60 bg-surface-2/40 p-4" key={index}>
                                    <dl className="grid grid-cols-2 gap-x-3 gap-y-2">
                                        {visibleColumns.map((column) => {
                                            const href = cellHref(record, index, column);
                                            return (
                                                <div className="min-w-0" key={column}>
                                                    <dt className="text-xs uppercase tracking-wide text-gray-500">{columnLabels?.[column] ?? humanizeKey(column, ti)}</dt>
                                                    <dd className="break-words text-sm text-gray-200">
                                                        {href ? (
                                                            <Link
                                                                href={href}
                                                                className="relative inline-flex items-center font-mono font-semibold text-teal-300 before:absolute before:-inset-x-1.5 before:-inset-y-2 before:content-[''] hover:text-teal-200 hover:underline max-md:min-h-11 max-md:min-w-11 max-md:justify-center max-md:before:content-none"
                                                            >
                                                                {cellText(record, column)}
                                                            </Link>
                                                        ) : (
                                                            cellText(record, column)
                                                        )}
                                                    </dd>
                                                </div>
                                            );
                                        })}
                                    </dl>
                                    {rowActions ? (
                                        <div className="mt-3 flex flex-wrap justify-end gap-2 border-t border-gray-700/50 pt-3">
                                            {rowActions(record, index, replaceRecord(index))}
                                        </div>
                                    ) : null}
                                </li>
                                );
                            })}
                        </ul>
                        ) : null}
                        {pager}
                    </>
                )}
                {footer && <div className="mt-4">{footer}</div>}
            </CardContent>
        </Card>
    );
}

export interface RecordDetailProps {
    title: string;
    /**
     * Nivel del título de la tarjeta. Por defecto h3 (tarjeta dentro de una
     * sección); una pantalla que la pinta justo bajo su h1 pasa "h2" para no
     * saltarse un nivel (axe heading-order, visto en /taxes con Lighthouse).
     */
    titleAs?: 'h2' | 'h3';
    description?: string;
    icon?: ReactNode;
    record: DataRecord | null;
    fetchRecord?: () => Promise<unknown>;
    emptyMessage?: string;
    /** CTA del estado vacío (primer paso: crear, importar, ir a...) */
    emptyAction?: ReactNode;
    /** Contenido adicional (botones de acción sobre el objeto, p.ej. regenerar) */
    actions?: ReactNode;
    /** Máximo de claves a mostrar; por defecto todas */
    maxKeys?: number;
    /** Claves internas/debug que no se muestran (p.ej. trace del backend). */
    hiddenKeys?: string[];
    /**
     * Etiquetas de campo por clave; las no mapeadas muestran la clave cruda
     * (nunca se ocultan), igual que `columnLabels` en RecordList. Sin este mapa
     * la tarjeta pintaba la clave del backend en mayúsculas («PLAN_EXISTS»).
     */
    columnLabels?: Record<string, string>;
    formatColumns?: Record<string, (value: unknown, record: DataRecord) => string>;
}

/** Tarjeta clave/valor para respuestas de objeto único (plan, drift, risk dashboard, reporte fiscal...) */
export function RecordDetail({
    title,
    titleAs,
    description,
    icon,
    record,
    fetchRecord,
    emptyMessage,
    emptyAction,
    actions,
    maxKeys = 24,
    hiddenKeys,
    columnLabels,
    formatColumns,
}: RecordDetailProps) {
    const ti = useT();
    const locale = useLocale();
    const resolvedEmptyMessage = emptyMessage ?? ti('data.emptyDefault');
    const [data, setData] = useState<DataRecord | null>(record);

    // F387: router.refresh() entrega un `record` nuevo; sin este sync la tarjeta
    // conserva el estado copiado una sola vez y no refleja el plan guardado.
    // Se ajusta durante el render (estado derivado de props), sin efecto.
    const [syncedRecord, setSyncedRecord] = useState(record);
    if (record !== syncedRecord) {
        setSyncedRecord(record);
        setData(record);
    }

    const refresh = async () => {
        if (!fetchRecord) return;
        try {
            const result = await fetchRecord();
            if (result === null) {
                // null = estado vacío honesto (p.ej. plan sin configurar)
                setData(null);
            } else if (typeof result === 'object' && !Array.isArray(result)) {
                setData(result as DataRecord);
            }
        } catch (error) {
            showErrorToast(error, { onRetry: refresh });
        }
    };

    const hidden = new Set((hiddenKeys ?? []).map((key) => key.toLowerCase()));
    const entries = data
        ? Object.entries(data)
              .filter(([key]) => !hidden.has(key.toLowerCase()))
              .slice(0, maxKeys)
        : [];

    return (
        <Card className="rounded-xl border-gray-700/60">
            <CardHeader className="flex flex-col gap-3 border-b border-gray-700/50 pb-4 sm:flex-row sm:items-center sm:justify-between sm:space-y-0">
                <div className="flex items-center gap-3">
                    {icon}
                    <div>
                        <CardTitle as={titleAs} className="text-lg font-semibold text-gray-100">{title}</CardTitle>
                        {description && <CardDescription className="mt-0.5 text-sm text-gray-500">{description}</CardDescription>}
                    </div>
                </div>
                {/* flex-wrap: a 320px «Refrescar» + la acción (p.ej. «Editar plan»,
                    109+8+135 ≈ 253px de min-content) desbordaban la tarjeta — medido en
                    prod 18-nov-2026: la pista del grid de /plan se iba a 301px sobre 288
                    disponibles. Al envolver, el min-content pasa a ser el botón más ancho
                    y en escritorio (sm:flex-row) sigue en una fila. */}
                <div className="flex flex-wrap items-center gap-2">
                    {fetchRecord && (
                        <Button
                            variant="ghost"
                            size="sm"
                            onClick={refresh}
                            className="gap-2 text-gray-400 hover:text-teal-400"
                        >
                            <RefreshCw className="h-4 w-4" aria-hidden="true" />
                            {ti('data.refresh')}
                        </Button>
                    )}
                    {actions}
                </div>
            </CardHeader>
            <CardContent className="pt-4">
                {!data || entries.length === 0 ? (
                    <EmptyState action={emptyAction} icon={Inbox} title={resolvedEmptyMessage} />
                ) : (
                    <div className="grid grid-cols-1 gap-px overflow-hidden rounded-xl border border-gray-700/50 bg-gray-700/40 sm:grid-cols-2">
                        {entries.map(([key, value]) => (
                            <div key={key} className="flex flex-col gap-1 bg-surface-0/70 p-3.5">
                                <span className="text-xs font-semibold uppercase tracking-wide text-gray-500">{columnLabels?.[key] ?? humanizeKey(key, ti)}</span>
                                <span className="break-words text-sm text-gray-200">
                                    <span className={formatColumns?.[key] ? "whitespace-pre-line" : "line-clamp-4"}>{formatColumns?.[key] ? formatColumns[key](value, data!) : displayedRecordValue(value, key, ti, locale)}</span>
                                </span>
                            </div>
                        ))}
                    </div>
                )}
            </CardContent>
        </Card>
    );
}
