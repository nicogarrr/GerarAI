'use client';

import { downloadBlob } from '@/lib/download-blob';
import { ownKey } from '@/lib/i18n/own-key';
import { useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Download, FileText, Receipt, RotateCcw, CheckCircle2, AlertTriangle, Clock, Inbox, RefreshCw, Landmark } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { EmptyState, EmptyLink } from '@/components/ui/empty-state';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { taxText } from '@/lib/taxes/tax-text';
import {
    formatRecordValue,
    RecordList,
    researchHrefFor,
    type DataRecord,
} from '@/components/data/RecordViews';
import { getTaxAdvisorPack, getTaxHoldings, getTaxReport, regenerateTaxReport } from '@/lib/actions/taxes.actions';
import { FilingSection, Modelo720Section } from '@/components/taxes/FilingSections';
import { InfoTip } from '@/components/ui/info-tip';
import { PlainSummary } from '@/components/ui/experience-mode';
import ImportIBKRButton from '@/components/portfolio/ImportIBKRButton';
import TaxHarvestTab from '@/components/taxes/TaxHarvestTab';
import { recordDetailKey } from '@/components/taxes/record-detail-key';
import { asTaxTab, type TaxTab } from '@/lib/taxes/tabs';
import { reportForYear, type ReportOverride } from '@/lib/taxes/report-state';
import { isValidCurrencyCode, USER_TZ } from '@/lib/format';
import { useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import type { Formatters } from '@/lib/format';
import { showErrorToast } from '@/lib/toast';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { onTheFlyReportNote } from '@/lib/taxes/report-note';
import { TAX_HOLDING_MONEY_COLUMNS, formatHoldingCell } from '@/lib/taxes/holding-money';
import { manualReviewCount } from '@/lib/taxes/review-count';
import { washSaleRuleText } from '@/lib/taxes/wash-sale-rule';

interface TaxesViewProps {
    initialHoldings: DataRecord[];
    initialReport: DataRecord | null;
    initialThresholds720: DataRecord | null;
    initialFile720: DataRecord | null;
    initialThresholds720Unavailable?: boolean;
    year: number;
    userId?: string;
    initialTab?: TaxTab;
}

/** Contexto de copy y formato ligado al locale activo: las funciones puras
 *  de abajo no pueden llamar hooks, así que la vista se lo inyecta. */
type TaxI18n = { t: TFunction; f: Formatters };

/** El endpoint envuelve las métricas en {summary, dividends, realized, misc}:
 *  para mostrarlas se aplana `summary` (métricas fiscales legibles) y se
 *  conserva generated_at; las listas crudas no se pintan como JSON. */
function toDisplayReport(raw: DataRecord | null, i18n: TaxI18n): DataRecord | null {
    if (!raw || typeof raw !== 'object') return null;
    const summary = raw.summary;
    // Sin summary no hay informe generado (estado `not_generated` del GET,
    // BCF-10): la vista muestra su estado vacío con «Regenerar», nunca una
    // rejilla de claves del envoltorio como si fueran cifras.
    if (summary === null || typeof summary !== 'object' || Array.isArray(summary)) return null;
    const display: DataRecord = { ...(summary as DataRecord) };
    if (raw.generated_at) display.generated_at = raw.generated_at;
    const filing = raw.filing && typeof raw.filing === 'object' && !Array.isArray(raw.filing)
        ? raw.filing as DataRecord
        : null;
    const humanized = humanizeTaxReport(display, i18n, filing);
    // F183/BCF-10: sin `generated_at` y con `persisted=false` el informe
    // aún no se ha generado: la fila «Generado» lo declara en lugar de
    // simplemente no existir.
    const onTheFly = onTheFlyReportNote(raw) ? i18n.t('taxes.values.onTheFlyNote') : null;
    if (onTheFly) humanized[i18n.t('taxes.labels.generatedAt')] = onTheFly;
    return humanized;
}

/** Aviso de informe guardado con un criterio de cálculo anterior. Sale del
 *  bloque `versioning` que calcula el backend (tax_report_versioning.py): la UI
 *  no decide nada, solo lo muestra. Sin `versioning` (backend antiguo) o con
 *  `stale` distinto de true no hay aviso. */
function staleReportNotice(raw: DataRecord | null, tFn: TFunction): string | null {
    const versioning = raw?.versioning;
    if (!versioning || typeof versioning !== 'object' || Array.isArray(versioning)) return null;
    if ((versioning as DataRecord).stale !== true) return null;
    const outdated = (versioning as DataRecord).outdated;
    const markers = Array.isArray(outdated) ? outdated : [];
    const dataChanged = markers.some((item) => (item as DataRecord | null)?.reason === 'datos_cambiados');
    if (dataChanged) return tFn('taxes.stale.noticeDataChanged');
    const missing = markers.some((item) => (item as DataRecord | null)?.reason === 'criterio_no_registrado');
    const why = missing
        ? tFn('taxes.stale.reasonUnregistered')
        : tFn('taxes.stale.reasonOutdated');
    return tFn('taxes.stale.notice', { why });
}

/** Claves conocidas del resumen fiscal (F20) -> clave del diccionario i18n.
 *  Las claves desconocidas se humanizan (snake_case -> frase) sin ocultarse. */
const TAX_LABEL_KEYS: Record<string, string> = {
    fiscal_year: 'taxes.labels.fiscalYear',
    base_currency: 'taxes.labels.baseCurrency',
    total_dividends_base: 'taxes.labels.totalDividendsBase',
    total_withholding_base: 'taxes.labels.totalWithholdingBase',
    total_realized_gain_base: 'taxes.labels.totalRealizedGainBase',
    total_blocked_loss_base: 'taxes.labels.totalBlockedLossBase',
    net_taxable_base: 'taxes.labels.netTaxableBase',
    wash_sale_rule: 'taxes.labels.washSaleRule',
    wash_sale_criterion: 'taxes.labels.washSaleCriterion',
    wash_sale_pending_classification: 'taxes.labels.washSalePendingClassification',
    wash_sale_basis: 'taxes.labels.washSaleBasis',
    fiscal_disclaimer: 'taxes.labels.fiscalDisclaimer',
    wash_sale_window_open: 'taxes.labels.washSaleWindowOpen',
    dividend_count: 'taxes.labels.dividendCount',
    sell_count: 'taxes.labels.sellCount',
    over_sell: 'taxes.labels.overSell',
    cost_unknown: 'taxes.labels.costUnknown',
    cancelled_lot: 'taxes.labels.cancelledLot',
    method: 'taxes.labels.method',
    securities_fx_criterion: 'taxes.labels.securitiesFxCriterion',
    currency_ledger_criterion: 'taxes.labels.currencyLedgerCriterion',
    currency_ledger_status: 'taxes.labels.currencyLedgerStatus',
    currency_ledger_gain_base: 'taxes.labels.currencyLedgerGainBase',
    currency_ledger_reason: 'taxes.labels.currencyLedgerReason',
    currency_ledger_blocked_loss_base: 'taxes.labels.currencyLedgerBlockedLossBase',
    currency_ledger_note: 'taxes.labels.currencyLedgerNote',
    currency_ledger_by_currency: 'taxes.labels.currencyLedgerByCurrency',
    incomplete_fx: 'taxes.labels.incompleteFx',
    missing_fx: 'taxes.labels.missingFx',
    generated_at: 'taxes.labels.generatedAt',
    unattributed_tickers: 'taxes.labels.unattributedTickers',
    unattributed_dividends_base: 'taxes.labels.unattributedDividendsBase',
    inconsistent_cash_rows: 'taxes.labels.inconsistentCashRows',
    zero_cost_buys: 'taxes.labels.zeroCostBuys',
    ambiguous_cash: 'taxes.labels.ambiguousCash',
    manual_review: 'taxes.labels.manualReview',
    duplicate_movements: 'taxes.labels.duplicateMovements',
    pending_split: 'taxes.labels.pendingSplit',
    mixed_currency: 'taxes.labels.mixedCurrency',
    unclassified_rows: 'taxes.labels.unclassifiedRows',
};

function humanizeKey(key: string, tFn: TFunction): string {
    const known = ownKey(TAX_LABEL_KEYS, key);
    if (known) return tFn(known as Parameters<TFunction>[0]);
    const words = key.replaceAll('_', ' ').trim();
    return words.charAt(0).toUpperCase() + words.slice(1);
}

/** El backend etiqueta el efectivo sin compañía resuelta como
 *  `UNATTRIBUTED:SIMBOLO` (o `UNATTRIBUTED:DIVISA:ACCION` cuando ni eso se
 *  recuperó). Es un identificador interno estable, no copy de UI: aquí se
 *  traduce conservando el símbolo, que es la parte útil. */
function humanizeUnattributedTicker(item: string, tFn: TFunction): string {
    const match = /^UNATTRIBUTED:(.+)$/.exec(item);
    if (!match) return item;
    return tFn('taxes.values.unattributed', { symbol: match[1] });
}

/** Filas de caja inconsistentes del resumen: el importe es un CANDIDATO
 *  (price x quantity no canónica), nunca un pago medido; se lista legible
 *  para su revisión manual en vez de volcarse como objeto crudo. */
function formatInconsistentCashRows(value: unknown, i18n: TaxI18n): string {
    if (!Array.isArray(value) || value.length === 0) return i18n.t('taxes.values.noneF');
    return (value as DataRecord[]).map((row) => {
        const ticker = typeof row.ticker === 'string' && row.ticker ? row.ticker : i18n.t('common.na');
        const date = typeof row.date === 'string' && row.date
            ? i18n.f.formatUserDate(row.date, undefined, i18n.t('common.na'))
            : i18n.t('common.na');
        const action = typeof row.action === 'string' && row.action ? row.action : i18n.t('common.na');
        // Una divisa ausente o rara NUNCA se sustituye (regla de lib/format):
        // sin divisa válida el importe se omite, no se etiqueta como EUR.
        const code = typeof row.currency === 'string' ? row.currency.trim().toUpperCase() : '';
        const currency = isValidCurrencyCode(code) ? code : null;
        const amount = row.amount === null || row.amount === undefined || currency === null
            ? null
            : `${i18n.f.formatMoney(row.amount as number | string, currency)} ${i18n.t('taxes.values.candidate')}`;
        return [ticker, date, action, amount].filter((part) => part !== null).join(' · ');
    }).join(' | ');
}

/** Convierte el resumen fiscal a filas etiquetadas con valores formateados
 *  (importes con divisa, listas de tickers, fechas). Nunca inventa: los null
 *  quedan como `NA` («N/D») y las claves raras se humanizan. */
/** Frases del backend en el resumen: en inglés se traducen; en castellano, tal cual. */
function summaryText(value: string, i18n: TaxI18n): string {
    return i18n.f.locale === 'en' ? taxText(value, 'en') : value;
}

function humanizeTaxReport(summary: DataRecord, i18n: TaxI18n, filing: DataRecord | null = null): DataRecord {
    const tFn = i18n.t;
    // Subunidades (GBp = peniques) conservan su forma, como en
    // lib/taxes/holding-money: rotularlas GBP multiplica la lectura x100.
    const rawCurrency = typeof summary.base_currency === 'string' ? summary.base_currency.trim() : '';
    const currency = /^[A-Za-z]{3}$/.test(rawCurrency)
        ? (['GBp', 'GBX', 'GBx', 'ZAc', 'ILa'].includes(rawCurrency) ? rawCurrency : rawCurrency.toUpperCase())
        : 'EUR';
    const moneyKeys = new Set([
        'total_dividends_base',
        'total_withholding_base',
        'total_realized_gain_base',
        'total_blocked_loss_base',
        'net_taxable_base',
        'unattributed_dividends_base',
    ]);
    const listKeys = new Set(['wash_sale_window_open', 'over_sell', 'cost_unknown', 'cancelled_lot', 'missing_fx', 'unattributed_tickers', 'ambiguous_cash', 'pending_split', 'mixed_currency', 'wash_sale_pending_classification']);
    // La causa del null importa: con FX presente pero una fila de caja
    // ambigua sin resolver, decir "faltan tipos de cambio" miente. Se
    // declaran ambas causas si coexisten.
    const missingFx = Array.isArray(summary.missing_fx) && summary.missing_fx.length > 0;
    // Solo la lista declara caja ambigua: `manual_review` también se activa
    // por duplicados/sin clasificar/etc. y atribuirle el N/D a la caja
    // inventaba la causa.
    const ambiguousCash = Array.isArray(summary.ambiguous_cash) && summary.ambiguous_cash.length > 0;
    const overSold = Array.isArray(summary.over_sell) ? summary.over_sell.map(String) : [];
    const costUnknown = Array.isArray(summary.cost_unknown) ? summary.cost_unknown.map(String) : [];
    const nullReason = [
        overSold.length > 0 ? tFn('taxes.values.reasonOversell', { tickers: overSold.join(', ') }) : null,
        costUnknown.length > 0
            ? tFn('taxes.values.reasonCostUnknown', { tickers: costUnknown.join(', ') })
            : null,
        ambiguousCash ? tFn('taxes.values.reasonAmbiguousCash') : null,
        missingFx ? tFn('taxes.values.reasonMissingFx') : null,
    ].filter(Boolean).join(tFn('taxes.values.reasonJoin'));
    // N/D nunca mudo: un informe guardado antiguo (p. ej. de octubre) puede
    // traer totales nulos sin las listas que hoy explican la causa; sin
    // motivo tras la (i) el usuario no sabe si falta un dato o hay que
    // regenerar el informe.
    const nullLabel = `${i18n.t('common.na')} (${nullReason || tFn('taxes.values.reasonNotComputed')})`;
    const pendingWash = Array.isArray(summary.wash_sale_pending_classification) ? summary.wash_sale_pending_classification : [];
    const affectedByWash = new Set(['total_realized_gain_base', 'total_blocked_loss_base', 'net_taxable_base']);
    const display: DataRecord = {};
    for (const [key, value] of Object.entries(summary)) {
        const label = humanizeKey(key, tFn);
        if (key === 'fiscal_year') {
            // Un ejercicio no es una cantidad: como número, el detalle lo
            // agrupaba con separador de miles («2.026»).
            display[label] = i18n.f.formatYear
                ? i18n.f.formatYear(value as number | string, i18n.t('common.na'))
                : value === null || value === undefined ? i18n.t('common.na') : String(value);
        } else if (key === 'manual_review') {
            // Mismo conteo que la tarjeta de preparación y la cola del
            // asistente (manualReviewCount): el booleano del resumen excluye
            // ventas descubiertas, coste desconocido, FX, coste 0 y las
            // revisiones de filing, y el detalle decía «No» con 7 puntos
            // en revisión en la tarjeta.
            const reviewCount = manualReviewCount(summary, filing);
            display[label] = reviewCount > 0
                ? tFn('taxes.cockpit.checkManualReviewIssues', { count: reviewCount })
                : value === true
                    ? tFn('taxes.values.yes')
                    : tFn('taxes.values.no');
        } else if (moneyKeys.has(key)) {
            display[label] = value === null || value === undefined
                ? pendingWash.length > 0 && affectedByWash.has(key)
                    ? `${tFn('common.na')} (${tFn('taxes.values.washRulePending')}: ${pendingWash.join(', ')})`
                    : nullLabel
                : i18n.f.formatMoney(value as number | string, currency);
        } else if (listKeys.has(key)) {
            display[label] = Array.isArray(value) && value.length > 0
                ? value.map((item) => humanizeUnattributedTicker(String(item), tFn)).join(', ')
                : tFn('taxes.values.noneM');
        } else if (key === 'inconsistent_cash_rows') {
            display[label] = formatInconsistentCashRows(value, i18n);
        } else if (key === 'duplicate_movements' || key === 'unclassified_rows') {
            // Copias exactas / filas sin clasificar: se listan legibles para
            // su revisión; la copia duplicada no entró en el cálculo.
            const rows = Array.isArray(value) ? (value as DataRecord[]) : [];
            display[label] = rows.length > 0
                ? rows.map((row) => [
                    typeof row.ticker === 'string' ? row.ticker : null,
                    typeof row.date === 'string' && row.date
                        ? i18n.f.formatUserDate(row.date, undefined, i18n.t('common.na'))
                        : null,
                    typeof row.action === 'string' ? row.action : null,
                ].filter((part) => typeof part === 'string' && part).join(' · ')).join(' | ')
                : tFn('taxes.values.noneM');
        } else if (key === 'zero_cost_buys') {
            // Compras a precio 0 (regalo / spin-off): aceptadas, pero a revisar.
            const rows = Array.isArray(value) ? (value as DataRecord[]) : [];
            display[label] = rows.length > 0
                ? rows.map((row) => `${String(row.ticker)} ${typeof row.date === 'string' && row.date ? i18n.f.formatUserDate(row.date, undefined, i18n.t('common.na')) : i18n.t('common.na')} · ${typeof row.label === 'string' && row.label ? summaryText(row.label, i18n) : tFn('taxes.values.zeroCostDefault')}`).join(' · ')
                : tFn('taxes.values.noneF');
        } else if (key === 'wash_sale_rule') {
            display[label] = washSaleRuleText(value, pendingWash, tFn);
        } else if (key === 'wash_sale_criterion') {
            display[label] = value === 'es_irpf_by_listing_v1' ? tFn('taxes.values.washCriterionByListing') : tFn('common.na');
        } else if (key === 'wash_sale_basis') {
            display[label] = ({ 'manual-aeat-2025': tFn('taxes.values.washBasisManualAeat2025') } as Record<string, string>)[String(value)] ?? String(value);
        } else if (key === 'securities_fx_criterion') {
            display[label] = ({ dgt_native_gain_sale_date_v1: tFn('taxes.values.securitiesFxDgt') } as Record<string, string>)[String(value)] ?? String(value);
        } else if (key === 'currency_ledger_status') {
            display[label] = ({
                not_computed: tFn('taxes.ledger.notComputed'),
                incomplete: tFn('taxes.ledger.incomplete'),
                computed: tFn('taxes.ledger.computed'),
            } as Record<string, string>)[String(value)] ?? String(value);
        } else if (key === 'currency_ledger_gain_base' || key === 'currency_ledger_blocked_loss_base') {
            // Importe fiscal en EUR con el idioma activo, como el resto de
            // importes; un float crudo («1234.5678») no es una cifra legible
            // (antes, en inglés, salía «4.100,00 €» con el formateador suelto).
            display[label] = value === null || value === undefined ? tFn('taxes.ledger.notComputed') : i18n.f.formatMoney(value as number | string, currency);
        } else if (key === 'currency_ledger_by_currency') {
            const byCurrency = (value ?? {}) as Record<string, { status?: string; gain_base?: number | null; unconverted?: number | null }>;
            const names: Record<string, string> = {
                not_computed: tFn('taxes.ledger.notComputed'),
                incomplete: tFn('taxes.ledger.incomplete'),
                computed: tFn('taxes.ledger.computed'),
            };
            const parts = Object.entries(byCurrency).map(([cur, v]) => `${cur}: ${v.gain_base === null || v.gain_base === undefined ? tFn('taxes.ledger.notComputed') : i18n.f.formatMoney(v.gain_base, currency)} (${names[String(v.status)] ?? String(v.status)}${v.unconverted === null || v.unconverted === undefined ? '' : `, ${tFn('taxes.ledger.unconverted', { amount: i18n.f.formatNumber(v.unconverted, { maximumFractionDigits: 2 }), currency: cur })}`})`);
            display[label] = parts.length > 0 ? parts.join(' · ') : tFn('taxes.ledger.noConversions');
        } else if (key === 'currency_ledger_reason') {
            display[label] = typeof value === 'string' && value ? summaryText(value, i18n) : tFn('taxes.values.noneM');
        } else if ((key === 'fiscal_disclaimer' || key === 'currency_ledger_note') && typeof value === 'string') {
            display[label] = summaryText(value, i18n);
        } else if (key === 'method') {
            display[label] = ({ fifo: tFn('taxes.values.methodFifo') } as Record<string, string>)[String(value).toLowerCase()] ?? String(value);
        } else if (key === 'generated_at') {
            // Sin fecha válida no hay fila «Generado: N/D» en la cabecera:
            // el estado (guardado/al vuelo/desactualizado) ya se declara
            // aparte y un N/D ahí no aporta nada.
            if (typeof value === 'string' && value && !Number.isNaN(Date.parse(value))) {
                display[label] = i18n.f.formatUserDateTime(value);
            }
        } else if (typeof value === 'boolean') {
            display[label] = value ? tFn('taxes.values.yes') : tFn('taxes.values.no');
        } else {
            display[label] = value;
        }
    }
    if (!('manual_review' in summary)) {
        const reviewCount = manualReviewCount(summary, filing);
        if (reviewCount > 0) {
            display[tFn('taxes.labels.manualReview')] =
                tFn('taxes.cockpit.checkManualReviewIssues', { count: reviewCount });
        }
    }
    return display;
}

function csvCell(value: string): string {
    return `"${value.replaceAll('"', '""')}"`;
}

/** Serialización COMPLETA para la exportación. Los formateadores de pantalla
 *  (describeValue/formatRecordValue) truncan entradas («+N más») y caracteres
 *  («…» a los 400) para caber en una celda con clamp: un resumen fiscal
 *  descargable no puede perder datos (perdía 16 de 22 campos del summary y
 *  la sección loss_compensation entera). Mismo formato «clave: valor · …». */
function csvFullValue(value: unknown, tFn: TFunction, depth = 8): string {
    if (value === null || value === undefined) return '—';
    if (typeof value === 'boolean') return value ? tFn('taxes.values.yes') : tFn('taxes.values.no');
    if (typeof value === 'number') return String(value);
    if (typeof value === 'string') return value;
    if (value instanceof Date) return value.toISOString();
    if (depth <= 0) return JSON.stringify(value);
    if (Array.isArray(value)) {
        if (value.length === 0) return '—';
        return value.map((item) => csvFullValue(item, tFn, depth - 1)).join(' · ');
    }
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return '—';
    return entries
        .map(([key, item]) => `${humanizeKey(key, tFn)}: ${csvFullValue(item, tFn, depth - 1)}`)
        .join(' · ');
}

/** Neutraliza fórmulas de hoja de cálculo (convención `_csv_cell` del
 *  backend, export.py): si el valor ORIGINAL es texto y empieza por
 *  = + - @ | %, la celda lleva prefijo '. Un número negativo (-10) queda
 *  intacto: las hojas ya lo parsean como número; una cadena '-10' sí se
 *  neutraliza, igual que el backend (isinstance str). Las comillas de
 *  csvCell solo protegen la estructura del CSV, no la interpretación
 *  como fórmula. */
function csvExportCell(value: unknown, tFn: TFunction): string {
    const text = csvFullValue(value, tFn);
    // CF-12: un array/objeto serializado también puede empezar por el
    // carácter de fórmula (['=cmd'] -> '=cmd'); solo un número/booleano
    // original queda intacto, porque su texto no es una fórmula escrita.
    if (typeof value !== 'number' && typeof value !== 'boolean' && /^[=+\-@|%]/.test(text)) {
        return csvCell(`'${text}`);
    }
    return csvCell(text);
}

/** Descarga un resumen fiscal (informe + posiciones) como CSV generado en cliente */
function downloadTaxSummary(holdings: DataRecord[], report: DataRecord | null, year: number, tFn: TFunction) {
    const lines: string[] = [`informe_fiscal,${year}`, ''];
    lines.push('seccion,clave,valor');
    if (report) {
        for (const [key, value] of Object.entries(report)) {
            lines.push(`informe,${csvExportCell(key, tFn)},${csvExportCell(value, tFn)}`);
        }
    } else {
        lines.push(`informe,sin_informe,${tFn('taxes.csv.noReport')}`);
    }
    lines.push('');
    if (holdings.length > 0) {
        // Sin recorte: la exportación se anuncia completa (ver csvFullValue)
        // y slice(0, 12) perdía en silencio las columnas 13+ de las
        // posiciones fiscales (coste/plusvalía según el orden de claves).
        const headers = Array.from(
            new Set(holdings.flatMap((holding) => Object.keys(holding))),
        );
        lines.push(headers.map((header) => csvExportCell(header, tFn)).join(','));
        for (const holding of holdings) {
            lines.push(
                headers.map((header) => csvExportCell(holding[header], tFn)).join(','),
            );
        }
    }
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    downloadBlob(`resumen-fiscal-${year}.csv`, blob);
}

/** Ejercicio sin actividad: informe con listas vacías (no ausentes) y sin posiciones. */
function isEmptyTaxYear(report: unknown, holdings: readonly unknown[]): boolean {
    if (holdings.length > 0 || !report || typeof report !== 'object') return false;
    const r = report as Record<string, unknown>;
    return ['dividends', 'realized', 'misc'].every((key) => Array.isArray(r[key]) && (r[key] as unknown[]).length === 0);
}

export default function TaxesView({ initialHoldings, initialReport, initialThresholds720, initialFile720, initialThresholds720Unavailable, year, userId, initialTab = 'resumen' }: TaxesViewProps) {
    const router = useRouter();
    const ti = useT();
    const f = useFormat();
    const i18n: TaxI18n = { t: ti, f };
    const [activeTab, setActiveTab] = useState<TaxTab>(initialTab);
    // La cosecha solo se pide cuando se abre su pestaña; después se conserva
    // montada y oculta para no repetir el escaneo al volver.
    const [harvestVisited, setHarvestVisited] = useState(initialTab === 'cosecha');
    const [regenerating, setRegenerating] = useState(false);
    const [refreshingReport, setRefreshingReport] = useState(false);
    const [downloadingPack, setDownloadingPack] = useState(false);
    // F260: el informe mostrado se DERIVA del año pedido (reportForYear), no
    // se copia a un estado espejo. Un useState(initialReport) + useEffect de
    // resync dejaba un render intermedio con el informe viejo: RecordDetail se
    // remontaba (key con year) capturando ese informe viejo, y el título
    // decía «Informe fiscal 2025» con el contenido de 2026. Solo se guarda el
    // override de «Regenerar», etiquetado con su ejercicio.
    const [override, setOverride] = useState<ReportOverride | null>(null);
    const [reportKey, setReportKey] = useState(0);
    const [holdingPage, setHoldingPage] = useState(0);
    const holdingPages = Math.max(1, Math.ceil(initialHoldings.length / 10));
    const currentHoldingPage = Math.min(holdingPage, holdingPages - 1);
    const report = reportForYear(override, initialReport, year);
    const staleNotice = staleReportNotice(report, ti);
    const emptyYear = isEmptyTaxYear(report, initialHoldings);

    const handleYearChange = (next: string) => {
        const parsed = Number.parseInt(next, 10);
        if (!Number.isInteger(parsed)) return;
        setHoldingPage(0);
        const query = new URLSearchParams({ year: String(parsed) });
        if (activeTab !== 'resumen') query.set('tab', activeTab);
        router.push(`/taxes?${query.toString()}`);
    };

    const handleTabChange = (value: string) => {
        const tab = asTaxTab(value);
        setActiveTab(tab);
        if (tab === 'cosecha') setHarvestVisited(true);
        // La pestaña queda en la URL para que un enlace directo abra lo mismo.
        if (typeof window !== 'undefined') {
            const url = new URL(window.location.href);
            if (tab === 'resumen') url.searchParams.delete('tab');
            else url.searchParams.set('tab', tab);
            window.history.replaceState(null, '', url.pathname + url.search + url.hash);
        }
    };

    const handleRegenerate = async () => {
        setRegenerating(true);
        try {
            await regenerateTaxReport(year);
            // Recarga el reporte recien regenerado (POST regenerate) para que
            // la vista muestre los datos nuevos sin recarga manual.
            const fresh = (await getTaxReport(year).catch(() => null)) as DataRecord | null;
            if (fresh) {
                setOverride({ year, report: fresh });
                setReportKey((key) => key + 1);
            } else {
                setOverride(null);
                router.refresh();
            }
            toast.success(ti('taxes.toastRegenerated', { year }));
        } catch (error) {
            showErrorToast(error, { onRetry: handleRegenerate });
        } finally {
            setRegenerating(false);
        }
    };

    const handleDownloadAdvisorPack = async () => {
        setDownloadingPack(true);
        try {
            const pack = await getTaxAdvisorPack(year);
            downloadBlob(
                pack.filename || `pack-asesor-${year}.csv`,
                new Blob([pack.content], { type: 'text/csv;charset=utf-8' }),
            );
            toast.success(ti('taxes.toastAdvisorPackDownloaded', { year }));
        } catch (error) {
            showErrorToast(error, { onRetry: handleDownloadAdvisorPack });
        } finally {
            setDownloadingPack(false);
        }
    };

    const handleRefreshReport = async () => {
        setRefreshingReport(true);
        try {
            const fresh = (await getTaxReport(year)) as DataRecord | null;
            if (fresh) {
                setOverride({ year, report: fresh });
                setReportKey((key) => key + 1);
            }
        } catch (error) {
            showErrorToast(error, { onRetry: handleRefreshReport });
        } finally {
            setRefreshingReport(false);
        }
    };

    // El año civil viene del reloj del navegador: leerlo en el render rompe la
    // hidratación en la frontera de año. Se arranca con un estado fijo (0) y se
    // fija el año real en el primer efecto.
    const currentYear = useSyncExternalStore(
        () => () => {},
        // Año civil del usuario (Europe/Madrid), igual que el servidor en taxes/page.tsx.
        () => Number(new Intl.DateTimeFormat('en-CA', { timeZone: USER_TZ, year: 'numeric' }).format(new Date())),
        () => 0,
    );
    // El ejercicio pedido ya viene del servidor: debe tener una opción en
    // SSR y tras hidratar, incluso si no está entre los seis años recientes.
    const recentYears = currentYear === 0
        ? []
        : Array.from({ length: 6 }, (_, index) => currentYear - index);
    const yearOptions = [...new Set([year, ...recentYears])].sort((a, b) => b - a);

    const displayReport = toDisplayReport(report, i18n);
    const summaryRaw = (report?.summary && typeof report.summary === 'object' && !Array.isArray(report.summary)
        ? report.summary
        : {}) as DataRecord;
    const filingRaw = (report?.filing && typeof report.filing === 'object' && !Array.isArray(report.filing)
        ? report.filing
        : null) as DataRecord | null;
    const heroLabelKeys = new Set([
        ti('taxes.labels.totalRealizedGainBase'),
        ti('taxes.labels.totalDividendsBase'),
        ti('taxes.labels.totalWithholdingBase'),
        ti('taxes.labels.netTaxableBase'),
    ]);
    // El aviso legal vive tras la ÚNICA (i) de la cabecera de página
    // (FiscalNotice); aquí no se repite otra (i) ni entra en el detalle.
    // La fecha de generación va en la cabecera del informe, no duplicada
    // en la rejilla de detalle.
    const detailEntries = displayReport
        ? Object.entries(displayReport).filter(
            ([key]) => key.toLowerCase() !== 'trace' && !heroLabelKeys.has(key)
                && key !== ti('taxes.labels.fiscalDisclaimer')
                && key !== ti('taxes.labels.generatedAt'),
        )
        : [];
    const generatedLabel = displayReport?.[ti('taxes.labels.generatedAt')];
    const reportState = staleNotice
        ? ti('taxes.report.stateStale')
        : report?.persisted === false
            ? ti('taxes.report.stateOnTheFly')
            : report?.persisted === true
                ? ti('taxes.report.stateSaved')
                : null;
    const baseCurrency = typeof summaryRaw.base_currency === 'string' && summaryRaw.base_currency
        ? summaryRaw.base_currency.toUpperCase()
        : 'EUR';
    const missingFxList = Array.isArray(summaryRaw.missing_fx) ? summaryRaw.missing_fx.map(String) : [];
    const fxIncomplete = Boolean(summaryRaw.incomplete_fx) || missingFxList.length > 0;
    const dtRaw = (filingRaw?.double_taxation && typeof filingRaw.double_taxation === 'object'
        ? filingRaw.double_taxation
        : {}) as DataRecord;
    const reviewCount = manualReviewCount(summaryRaw, filingRaw);
    const hasManualReview = summaryRaw.manual_review === true || reviewCount > 0;
    const duplicateMovements = Array.isArray(summaryRaw.duplicate_movements)
        ? summaryRaw.duplicate_movements : [];
    const inconsistentCash = Array.isArray(summaryRaw.inconsistent_cash_rows) ? summaryRaw.inconsistent_cash_rows : [];
    const zeroCostBuys = Array.isArray(summaryRaw.zero_cost_buys) ? summaryRaw.zero_cost_buys : [];
    const overSellList = Array.isArray(summaryRaw.over_sell) ? summaryRaw.over_sell.map(String) : [];
    const costUnknownList = Array.isArray(summaryRaw.cost_unknown) ? summaryRaw.cost_unknown.map(String) : [];
    const cancelledLotList = Array.isArray(summaryRaw.cancelled_lot) ? summaryRaw.cancelled_lot.map(String) : [];
    const ambiguousCashList = Array.isArray(summaryRaw.ambiguous_cash) ? summaryRaw.ambiguous_cash.map(String) : [];
    const uncoveredIssues = [...new Set([...overSellList, ...costUnknownList, ...cancelledLotList, ...ambiguousCashList])];
    const tmeManual = typeof filingRaw?.tme_percent_manual === 'number' ? filingRaw.tme_percent_manual : null;
    const categories720 = (initialThresholds720?.categories ?? {}) as DataRecord;
    const all720Below = ['valores', 'cuentas'].every(
        (key) => (categories720[key] as DataRecord | undefined)?.status === 'por_debajo',
    );
    // Los resultados y el borrador tienen alcances distintos. El chequeo
    // solo modela valores y cuentas; poder descargar valores no despeja lo demás.
    const downloadable720Draft = initialFile720?.available === true
        && typeof initialFile720.content === 'string' && initialFile720.content.length > 0;
    const modelo720Detail = initialThresholds720Unavailable
        ? ti('taxes.modelo720.unavailable')
        : downloadable720Draft
          ? ti('taxes.cockpit.checkModelo720Draft')
          : all720Below
            ? ti('taxes.cockpit.checkModelo720Below')
            : ti('taxes.cockpit.checkModelo720Scope');

    // [&>*]:min-w-0: a 768 px (md) la tarjeta «Posiciones fiscales» (min-content
    // 513 px) inflaba la vía implícita de esta grid y la página hacía scroll
    // horizontal; con min-w-0 cada tarjeta cabe y su tabla desliza dentro.
    return (
        <div className="grid gap-4 sm:gap-6 [&_a.font-mono]:inline-flex [&_a.font-mono]:min-h-11 [&_a.font-mono]:items-center [&>*]:min-w-0">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-3">
                    <label htmlFor="tax-year" className="text-sm text-gray-400">
                        {ti('taxes.year')}
                    </label>
                    <select
                        id="tax-year"
                        value={year}
                        onChange={(event) => handleYearChange(event.target.value)}
                        className="min-h-12 rounded-md border border-gray-700 bg-surface-2 px-3 text-base tabular-nums text-gray-200"
                    >
                        {yearOptions.map((option) => (
                            <option key={option} value={option}>
                                {option}
                            </option>
                        ))}
                    </select>
                </div>
                {userId ? (
                    <div className="flex flex-wrap items-center gap-2 sm:gap-3 max-sm:[&_svg]:mr-0">
                        <ImportIBKRButton userId={userId} />
                    </div>
                ) : null}
            </div>
            {staleNotice ? (
                <div
                    role="status"
                    data-testid="stale-report-notice"
                    className="flex flex-col items-start gap-3 rounded-lg border border-gray-700/60 bg-gray-800/20 p-3 text-sm text-gray-300 sm:flex-row sm:items-center"
                >
                    <span className="min-w-0 sm:flex-1">{staleNotice}</span>
                    <Button size="sm" variant="outline" onClick={handleRegenerate} disabled={regenerating}>
                        {ti('taxes.stale.regenerateNow')}
                    </Button>
                </div>
            ) : null}
            {emptyYear ? (
                <div
                    role="status"
                    data-testid="empty-tax-year"
                    className="rounded-lg border border-gray-800 bg-surface-1 p-4 text-sm text-gray-300"
                >
                    <p>{ti('taxes.emptyYear.message', { year })}</p>
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                        <Link href="/portfolio?anadir=1" className="inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                            {ti('taxes.emptyYear.addInvestment')}
                        </Link>
                        <Link href="/settings/conexiones" className="inline-flex min-h-11 items-center rounded-lg px-3 font-medium text-gray-300 hover:bg-gray-800 hover:text-gray-100">
                            {ti('taxes.emptyYear.connectIbkr')}
                        </Link>
                    </div>
                </div>
            ) : null}
            <Tabs value={activeTab} onValueChange={handleTabChange} className="gap-4">
                <TabsList aria-label={ti('taxes.tabs.ariaLabel')}>
                    <TabsTrigger value="resumen">
                        {ti('taxes.tabs.summary')}
                    </TabsTrigger>
                    <TabsTrigger value="irpf">
                        {ti('taxes.tabs.irpf')}
                    </TabsTrigger>
                    <TabsTrigger value="modelo720">
                        {ti('taxes.tabs.modelo720')}
                    </TabsTrigger>
                    <TabsTrigger value="cosecha">
                        {ti('taxes.tabs.harvest')}
                    </TabsTrigger>
                </TabsList>

                <TabsContent value="resumen" forceMount hidden={activeTab !== 'resumen'} className="m-0 space-y-6">
                    <Card key={recordDetailKey(year, reportKey)} className="rounded-xl border-gray-700/60">
                        <CardHeader className="flex flex-col gap-3 border-b border-gray-700/50 pb-4 sm:flex-row sm:items-center sm:justify-between sm:space-y-0">
                            <div className="flex items-center gap-3">
                                <FileText className="h-5 w-5 text-teal-400" />
                                <div>
                                    <CardTitle as="h2" className="text-lg font-semibold text-gray-100">
                                        {ti('taxes.report.title', { year })}
                                    </CardTitle>
                                    <CardDescription className="mt-0.5 text-sm text-gray-500">
                                        {ti('taxes.report.description')}
                                        {/* Fecha y estado del informe declarados en la
                                            cabecera: un informe generado en octubre no
                                            debe leerse como si fuera de hoy; si está
                                            desactualizado, el aviso de arriba y el botón
                                            «Regenerar» de esta cabecera lo resuelven. */}
                                        {generatedLabel ? (
                                            <span data-testid="report-generated-state" className="text-gray-400">
                                                {' · '}{ti('taxes.labels.generatedAt')}: {formatRecordValue(generatedLabel, ti)}
                                                {reportState ? <> · {reportState}</> : null}
                                            </span>
                                        ) : reportState ? (
                                            <span data-testid="report-generated-state" className="text-gray-400">
                                                {' · '}{reportState}
                                            </span>
                                        ) : null}
                                    </CardDescription>
                                </div>
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                                <Button
                                    variant="ghost"
                                    size="sm"
                                    onClick={handleRefreshReport}
                                    disabled={refreshingReport}
                                    className="gap-2 text-gray-400 hover:text-teal-400"
                                >
                                    <RefreshCw className={`h-4 w-4 ${refreshingReport ? 'animate-spin' : ''}`} aria-hidden="true" />
                                    {ti('taxes.cockpit.refreshReport')}
                                </Button>
                                <Button
                                    size="sm"
                                    variant="outline"
                                    onClick={handleDownloadAdvisorPack}
                                    disabled={downloadingPack || !report}
                                    className="gap-2 border-teal-800 text-teal-300 hover:border-teal-600"
                                >
                                    <Download className="h-4 w-4" />
                                    {ti('taxes.advisorPack')}
                                </Button>
                                <Button asChild size="sm" variant="outline" className="gap-2 border-teal-800 text-teal-300 hover:border-teal-600">
                                    <a href={`/api/taxes/report/${year}/pdf`} download>
                                        <FileText className="h-4 w-4" />
                                        {ti('taxes.pdfButton')}
                                    </a>
                                </Button>
                                <Button
                                    size="sm"
                                    variant="outline"
                                    onClick={handleRegenerate}
                                    disabled={regenerating}
                                    className="gap-2 border-gray-600 text-gray-300 hover:text-teal-400"
                                >
                                    <RotateCcw className={`h-4 w-4 ${regenerating ? 'animate-spin' : ''}`} />
                                    {ti('taxes.regenerate')}
                                </Button>
                            </div>
                        </CardHeader>
                        <CardContent className="space-y-5 pt-4">
                            <PlainSummary nextStep={ti('taxes.report.plainNext')}>
                                {ti('taxes.report.plain')}
                            </PlainSummary>
                            {!displayReport ? (
                                <EmptyState icon={Inbox} title={ti('taxes.noReport')} description={ti('taxes.noReportNext')} action={<EmptyLink href="/portfolio">{ti('taxes.noReportAction')}</EmptyLink>} />
                            ) : (
                                <>
                                    <section aria-label={ti('taxes.cockpit.kpiTitle')}>
                                        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                                            {[
                                                {
                                                    label: ti('taxes.cockpit.kpiRealizedGain'),
                                                    value: displayReport[ti('taxes.labels.totalRealizedGainBase')] ?? ti('common.na'),
                                                },
                                                {
                                                    label: ti('taxes.cockpit.kpiDividendsGross'),
                                                    value: displayReport[ti('taxes.labels.totalDividendsBase')] ?? ti('common.na'),
                                                },
                                                {
                                                    label: ti('taxes.cockpit.kpiWithholding'),
                                                    value: displayReport[ti('taxes.labels.totalWithholdingBase')] ?? ti('common.na'),
                                                },
                                                {
                                                    label: ti('taxes.cockpit.kpiNetBase'),
                                                    value: displayReport[ti('taxes.labels.netTaxableBase')] ?? ti('common.na'),
                                                },
                                            ].map((kpi) => {
                                                // N/D con motivo VISIBLE bajo la cifra:
                                                // tras la (i) no se veía en táctil y el
                                                // plusvalías N/D parecía un dato roto
                                                // sin causa. La (i) se conserva como
                                                // detalle, no como único sitio.
                                                const rawValue = formatRecordValue(kpi.value, ti);
                                                const naPrefix = `${ti('common.na')} (`;
                                                const naReason = rawValue.startsWith(naPrefix) && rawValue.endsWith(')')
                                                    ? rawValue.slice(naPrefix.length, -1)
                                                    : null;
                                                return (
                                                <div
                                                    key={kpi.label}
                                                    className="rounded-xl border border-gray-700/60 bg-surface-2/60 p-3.5"
                                                >
                                                    <p className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-gray-400">
                                                        {kpi.label}
                                                        {naReason ? (
                                                            <InfoTip label={kpi.label}>
                                                                <p>{naReason}</p>
                                                            </InfoTip>
                                                        ) : null}
                                                    </p>
                                                    <p className="mt-1.5 text-lg font-semibold tabular-nums text-gray-100">
                                                        {naReason ? ti('common.na') : rawValue}
                                                    </p>
                                                    {naReason ? (
                                                        <p className="mt-1 text-xs leading-5 text-gray-400">{naReason}</p>
                                                    ) : null}
                                                </div>
                                                );
                                            })}
                                        </div>
                                    </section>

                                    <section
                                        aria-labelledby="tax-readiness-heading"
                                        className="rounded-xl border border-gray-700/60 bg-surface-2/40 p-4"
                                    >
                                        <h3 id="tax-readiness-heading" className="mb-3 text-sm font-semibold text-gray-100">
                                            {ti('taxes.cockpit.readinessTitle')}
                                        </h3>
                                        <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                                            {[
                                                {
                                                    key: 'base-currency',
                                                    label: ti('taxes.cockpit.checkBaseCurrency'),
                                                    state: baseCurrency === 'EUR' ? 'ok' as const : 'review' as const,
                                                    detail: baseCurrency === 'EUR' ? 'EUR' : ti('taxes.cockpit.checkBaseCurrencyFail', { currency: baseCurrency }),
                                                },
                                                {
                                                    key: 'fx',
                                                    label: ti('taxes.cockpit.checkFx'),
                                                    state: fxIncomplete ? 'review' as const : 'ok' as const,
                                                    detail: missingFxList.length > 0 ? ti('taxes.cockpit.checkFxMissing', { tickers: missingFxList.join(', ') }) : null,
                                                },
                                                {
                                                    key: 'manual-review',
                                                    label: ti('taxes.cockpit.checkManualReview'),
                                                    state: hasManualReview ? 'review' as const : 'ok' as const,
                                                    // Mismo conteo que la cola del asistente
                                                    // (manualReviewCount): tarjeta, paso y
                                                    // detalle dicen el mismo número.
                                                    detail: reviewCount > 0
                                                        ? ti('taxes.cockpit.checkManualReviewIssues', {
                                                            count: reviewCount,
                                                        })
                                                        : hasManualReview
                                                            ? ti('taxes.cockpit.checkManualReviewNoCount')
                                                            : null,
                                                },
                                                {
                                                    key: 'inconsistent-cash',
                                                    label: ti('taxes.cockpit.checkInconsistentCash'),
                                                    state: inconsistentCash.length > 0 ? 'review' as const : 'ok' as const,
                                                    detail: inconsistentCash.length > 0 ? ti('taxes.cockpit.countRows', { count: inconsistentCash.length }) : null,
                                                },
                                                {
                                                    key: 'zero-cost',
                                                    label: ti('taxes.cockpit.checkZeroCostBuys'),
                                                    state: zeroCostBuys.length > 0 ? 'review' as const : 'ok' as const,
                                                    detail: zeroCostBuys.length > 0 ? ti('taxes.cockpit.countItems', { count: zeroCostBuys.length }) : null,
                                                },
                                                {
                                                    key: 'duplicate-movements',
                                                    label: ti('taxes.cockpit.checkDuplicates'),
                                                    state: duplicateMovements.length > 0 ? 'review' as const : 'ok' as const,
                                                    detail: duplicateMovements.length > 0
                                                        ? ti('taxes.cockpit.checkDuplicatesDetail', { count: duplicateMovements.length })
                                                        : null,
                                                },
                                                {
                                                    key: 'over-sell',
                                                    label: ti('taxes.cockpit.checkOverSell'),
                                                    state: uncoveredIssues.length > 0 ? 'review' as const : 'ok' as const,
                                                    detail: uncoveredIssues.length > 0 ? uncoveredIssues.join(', ') : null,
                                                },
                                                {
                                                    key: 'tme',
                                                    label: ti('taxes.cockpit.checkTme'),
                                                    state: tmeManual !== null ? 'ok' as const : 'pending' as const,
                                                    detail: tmeManual !== null
                                                        ? ti('taxes.cockpit.checkTmeApplied', {
                                                            percent: f.formatNumber(tmeManual, { maximumFractionDigits: 2 }),
                                                        })
                                                        : ti('taxes.cockpit.checkTmePending'),
                                                },
                                                {
                                                    key: 'modelo720',
                                                    label: ti('taxes.cockpit.checkModelo720'),
                                                    state: initialThresholds720 || initialFile720 || initialThresholds720Unavailable
                                                        ? 'review' as const : 'pending' as const,
                                                    detail: modelo720Detail,
                                                    href: `/taxes?year=${year}&tab=modelo720`,
                                                },
                                            ].map((item) => {
                                                const badgeClass = item.state === 'ok'
                                                    ? 'border-teal-500/40 bg-teal-500/10 text-teal-300'
                                                    : item.state === 'review'
                                                        ? 'border-gray-600/40 bg-gray-500/10 text-gray-400'
                                                        : 'border-gray-600/70 bg-surface-2 text-gray-300';
                                                const badgeLabel = item.state === 'ok'
                                                    ? ti('taxes.cockpit.statusOk')
                                                    : item.state === 'review'
                                                        ? ti('taxes.cockpit.statusReview')
                                                        : ti('taxes.cockpit.statusPending');
                                                return (
                                                    <li
                                                        key={item.key}
                                                        className="flex items-start justify-between gap-2 rounded-lg border border-gray-700/50 bg-surface-0/70 px-3 py-2.5 text-xs"
                                                    >
                                                        <div className="min-w-0">
                                                            <span className="font-medium text-gray-200">{item.label}</span>
                                                            {item.detail ? (
                                                                <p className="mt-0.5 text-gray-400">{item.detail}</p>
                                                            ) : null}
                                                            {item.href ? (
                                                                <Link
                                                                    href={item.href}
                                                                    className="mt-1 inline-flex min-h-[44px] items-center text-teal-300 underline underline-offset-2 sm:min-h-0"
                                                                >
                                                                    {ti('taxes.cockpit.checkModelo720DetailLink')}
                                                                </Link>
                                                            ) : null}
                                                        </div>
                                                        <span className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 font-medium ${badgeClass}`}>
                                                            {item.state === 'ok' ? (
                                                                <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                                                            ) : item.state === 'review' ? (
                                                                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                                                            ) : (
                                                                <Clock className="h-3 w-3" aria-hidden="true" />
                                                            )}
                                                            {badgeLabel}
                                                        </span>
                                                    </li>
                                                );
                                            })}
                                        </ul>
                                    </section>

                                    <div>
                                        <div className="mb-2">
                                            <h3 id="tax-details-heading" className="text-sm font-semibold text-gray-200">{ti('taxes.cockpit.detailsTitle')}</h3>
                                            <p className="text-xs text-gray-500">{ti('taxes.cockpit.detailsDescription')}</p>
                                        </div>
                                        <div className="grid grid-cols-1 gap-px overflow-hidden rounded-xl border border-gray-700/50 bg-gray-700/40 sm:grid-cols-2">
                                            {detailEntries.map(([key, value]) => (
                                                <div key={key} className="flex flex-col gap-1 bg-surface-0/70 p-3.5">
                                                    <span className="text-xs font-semibold uppercase tracking-wide text-gray-500">{key}</span>
                                                    <span className="break-words text-sm text-gray-200">
                                                        {formatRecordValue(value, ti)}
                                                    </span>
                                                </div>
                                            ))}
                                        </div>
                                    </div>
                                </>
                            )}
                        </CardContent>
                    </Card>

                </TabsContent>

                <TabsContent value="irpf" forceMount hidden={activeTab !== 'irpf'} className="m-0 space-y-6">
                    <FilingSection
                        key={`filing-${year}-${reportKey}`}
                        filing={(report?.filing as DataRecord | undefined) ?? null}
                        year={year}
                        dividends={Array.isArray(report?.dividends) ? (report.dividends as DataRecord[]) : []}
                        realized={Array.isArray(report?.realized) ? (report.realized as DataRecord[]) : []}
                        onPreview={(fresh) => setOverride({ year, report: fresh })}
                        onReset={() => setOverride(null)}
                    />

                    <RecordList
                        key={`holdings-${year}-${currentHoldingPage}`}
                        title={ti('taxes.holdings.title')}
                        titleAs="h2"
                        description={ti('taxes.holdings.description')}
                        icon={<Receipt className="h-5 w-5 text-teal-400" />}
                        records={initialHoldings.slice(currentHoldingPage * 10, (currentHoldingPage + 1) * 10)}
                        fetchRecords={async () => (await getTaxHoldings()).slice(currentHoldingPage * 10, (currentHoldingPage + 1) * 10)}
                        columns={['ticker', 'quantity', 'cost_basis', 'market_value', 'unrealized_pnl']}
                        columnLabels={{
                            ticker: ti('taxes.holdings.ticker'),
                            quantity: ti('taxes.holdings.quantity'),
                            cost_basis: ti('taxes.holdings.costBasis'),
                            market_value: ti('taxes.holdings.marketValue'),
                            unrealized_pnl: ti('taxes.holdings.unrealizedPnl'),
                            currency: ti('taxes.holdings.currency'),
                        }}
                        emptyMessage={ti('taxes.holdings.empty')}
                        formatColumns={Object.fromEntries([
                            // Cantidades fraccionadas (IBKR) con separadores del
                            // locale activo: «6.0572» crudo -> «6,0572» en es-ES.
                            // Hasta 6 decimales reales.
                            ['quantity', (value: unknown) => f.formatNumber(value as number | string, { maximumFractionDigits: 6 })],
                            ...TAX_HOLDING_MONEY_COLUMNS.map((column) => [
                                column,
                                (value: unknown, record: DataRecord) => formatHoldingCell(column, value, record, f.locale),
                            ]),
                        ])}
                        linkColumns={{ ticker: (record) => researchHrefFor(record) }}
                        footer={
                            <Button
                                size="sm"
                                variant="outline"
                                onClick={() => {
                                    downloadTaxSummary(initialHoldings, report, year, ti);
                                    toast.success(ti('taxes.toastExported', { year }));
                                }}
                                disabled={initialHoldings.length === 0 && !report}
                                className="gap-2 border-gray-600 text-gray-300 hover:text-teal-400"
                            >
                                <Download className="h-4 w-4" />
                                {ti('taxes.holdings.export')}
                            </Button>
                        }
                    />
                    {holdingPages > 1 && <nav aria-label={ti('taxes.holdings.navAria')} className="flex items-center justify-between gap-2">
                        <Button size="sm" variant="outline" disabled={currentHoldingPage === 0} onClick={() => setHoldingPage(currentHoldingPage - 1)}>{ti('taxes.holdings.prev')}</Button>
                        <span className="text-xs text-gray-400">{currentHoldingPage + 1} / {holdingPages} · {f.formatCount(initialHoldings.length, ti('taxes.holdings.position'), ti('taxes.holdings.positionPlural'))}</span>
                        <Button size="sm" variant="outline" disabled={currentHoldingPage + 1 >= holdingPages} onClick={() => setHoldingPage(currentHoldingPage + 1)}>{ti('taxes.holdings.next')}</Button>
                    </nav>}
                </TabsContent>

                <TabsContent value="modelo720" forceMount hidden={activeTab !== 'modelo720'} className="m-0 space-y-6">
                    {initialThresholds720 || initialThresholds720Unavailable ? (
                        <Modelo720Section thresholds={initialThresholds720} file720={initialFile720} unavailable={initialThresholds720Unavailable} />
                    ) : (
                        <Card className="rounded-xl border-gray-700/60">
                            <CardHeader className="border-b border-gray-700/50 pb-4">
                                <div className="flex items-center gap-3">
                                    <Landmark className="h-5 w-5 text-teal-400" />
                                    <div>
                                        <CardTitle as="h2" className="text-lg font-semibold text-gray-100">
                                            {ti('taxes.modelo720.title')}
                                        </CardTitle>
                                        <CardDescription className="mt-0.5 text-sm text-gray-500">
                                            {ti('taxes.modelo720.descCheck')}
                                        </CardDescription>
                                    </div>
                                </div>
                            </CardHeader>
                            <CardContent className="pt-4">
                                <p role="status" className="text-sm text-gray-400">
                                    {ti('taxes.modelo720.notGenerated')}
                                </p>
                            </CardContent>
                        </Card>
                    )}
                </TabsContent>

                <TabsContent value="cosecha" forceMount hidden={activeTab !== 'cosecha'} className="m-0">
                    {harvestVisited && currentYear > 0 ? (
                        year === currentYear ? <TaxHarvestTab key={year} year={year} /> : (
                            <Card className="flex flex-wrap items-center justify-between gap-4 p-4">
                                <p role="status" className="text-sm text-gray-300">
                                    {ti('taxes.harvest.unavailableForYear', { year })}
                                </p>
                                <Button variant="outline" onClick={() => handleYearChange(String(currentYear))}>
                                    {ti('taxes.harvest.openCurrentYear', { year: currentYear })}
                                </Button>
                            </Card>
                        )
                    ) : null}
                </TabsContent>
            </Tabs>
        </div>
    );
}
