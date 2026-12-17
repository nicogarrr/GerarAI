'use client';

import { downloadBlob } from '@/lib/download-blob';
import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { RecordList } from '@/components/data/RecordViews';
import TmePreviewForm from '@/components/taxes/TmePreviewForm';
import { useLocale, useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import { isValidCurrencyCode, type Formatters } from '@/lib/format';
import { Landmark, FileDown, AlertTriangle, Copy, Check, ChevronDown, ChevronRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { InfoTip } from '@/components/ui/info-tip';
import { taxText } from '@/lib/taxes/tax-text';
import { filingSectionKey } from '@/lib/taxes/section-keys';

/**
 * Secciones de declaración de la página Impuestos (Modelo 100 + Modelo 720).
 *
 * Cohesión: misma gramática visual que el resto de la vista (paneles con
 * borde gray-800, acentos teal). Honestidad: todo número viene del backend;
 * los estados sin datos se declaran (available=false, tri-estado
 * «desconocido», badges «estimativo») y nunca se presenta nada como listo
 * para declarar.
 */

type DataRecord = Record<string, unknown>;

function money(value: unknown, f: Formatters, t: TFunction): string {
    if (value === null || value === undefined) return t('common.na');
    return f.formatMoney(value as number | string, 'EUR');
}

/**
 * Descarga el fichero 720 tal cual lo genera el backend.
 *
 * El backend lo devuelve ya en ISO-8859-1 (spec AEAT) y saneado a caracteres
 * latin-1, así que cada carácter es un byte: se reconstruye el Uint8Array con
 * `charCodeAt & 0xff` en vez de dejar que el navegador lo guarde en UTF-8 y
 * corrompa el diseño de 500 bytes por registro.
 */
function downloadFile720(content: string, fileName: string) {
    const bytes = new Uint8Array(content.length);
    for (let index = 0; index < content.length; index += 1) {
        bytes[index] = content.charCodeAt(index) & 0xff;
    }
    downloadBlob(fileName, new Blob([bytes], { type: 'application/octet-stream' }));
}

function Section({ title, description, icon, children }: {
    title: string;
    description: string;
    icon: React.ReactNode;
    children: React.ReactNode;
}) {
    return (
        <section className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
            <header className="mb-4 flex items-start gap-3">
                <span className="mt-0.5">{icon}</span>
                <div>
                    <h2 className="text-lg font-semibold tracking-tight text-gray-100">{title}</h2>
                    <p className="mt-1 text-sm leading-6 text-gray-400">{description}</p>
                </div>
            </header>
            {children}
        </section>
    );
}

function CopyCasillaButton({ rawValue, label }: { rawValue: unknown; label: string }) {
    const t = useT();
    const f = useFormat();
    const [status, setStatus] = useState<'idle' | 'copied' | 'failed'>('idle');
    const copying = useRef(false);
    const copied = status === 'copied';

    useEffect(() => {
        if (!copied) return;
        const timer = setTimeout(() => setStatus('idle'), 1500);
        return () => clearTimeout(timer);
    }, [copied]);

    if (typeof rawValue !== 'number' || !Number.isFinite(rawValue)) return null;

    const handleCopy = async () => {
        if (copying.current) return;
        copying.current = true;
        setStatus('idle');
        const formatted = f.formatNumber(rawValue, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
            useGrouping: false,
        });
        try {
            const clipboard = navigator.clipboard;
            if (typeof clipboard?.writeText !== 'function') {
                setStatus('failed');
                return;
            }
            await clipboard.writeText(formatted);
            setStatus('copied');
        } catch {
            setStatus('failed');
        } finally {
            copying.current = false;
        }
    };

    return (
        <span className="flex min-w-0 flex-col items-end gap-1">
            <button
                type="button"
                onClick={handleCopy}
                aria-label={t('taxes.filing.copyAria', { casilla: label })}
                className="inline-flex min-h-12 min-w-0 items-center justify-center gap-1 rounded-md border border-gray-700/80 bg-surface-2 px-2.5 text-xs font-medium text-gray-300 transition hover:border-teal-500/60 hover:text-teal-300 focus-visible:outline-2 focus-visible:outline-teal-400 sm:min-h-7 sm:min-w-0 sm:px-2"
            >
                {copied ? (
                    <>
                        <Check className="h-3.5 w-3.5 text-teal-400" aria-hidden="true" />
                        <span>{t('taxes.filing.copiedLabel')}</span>
                    </>
                ) : (
                    <>
                        <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{t('taxes.filing.copyLabel')}</span>
                    </>
                )}
            </button>
            <span role="status" className={status === 'failed' ? 'text-xs text-gray-300' : 'sr-only'}>
                {status === 'failed' ? t('researchShared.blockActions.copyFailed') : copied ? t('taxes.filing.copiedLabel') : ''}
            </span>
        </span>
    );
}

function Row({ label, value, copyValue }: { label: string; value: React.ReactNode; copyValue?: unknown }) {
    return (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-700/40 py-2.5 text-sm last:border-0">
            <span className="text-gray-400">{label}</span>
            <span className="flex items-center gap-2 text-right font-medium tabular-nums text-gray-100">
                <span>{value}</span>
                {copyValue !== undefined && <CopyCasillaButton rawValue={copyValue} label={label} />}
            </span>
        </div>
    );
}

function CasillaGroup({ title, children }: { title: string; children: React.ReactNode }) {
    return (
        <div className="rounded-lg border border-gray-700/50 bg-surface-2/40 p-3.5">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-teal-300">{title}</h3>
            <div className="grid gap-0.5">{children}</div>
        </div>
    );
}

const CHIP_CLASS: Record<string, string> = {
    supera: 'border-gray-600/40 bg-gray-500/10 text-gray-400',
    por_debajo: 'border-teal-500/40 bg-teal-500/10 text-teal-300',
    desconocido: 'border-gray-600/70 bg-surface-2 text-gray-300',
    no_evaluable: 'border-gray-700/60 bg-surface-2/60 text-gray-500',
};

const CHIP_LABEL_KEYS: Record<string, Parameters<TFunction>[0]> = {
    supera: 'taxes.modelo720.chipSupera',
    por_debajo: 'taxes.modelo720.chipPorDebajo',
    desconocido: 'taxes.modelo720.chipDesconocido',
    no_evaluable: 'taxes.modelo720.chipNoEvaluable',
};

function Chip({ status }: { status: string }) {
    const t = useT();
    const known = CHIP_LABEL_KEYS[status] ? status : 'desconocido';
    return (
        <span className={`inline-block rounded-full border px-2 py-0.5 text-xs ${CHIP_CLASS[known]}`}>
            {t(CHIP_LABEL_KEYS[known])}
        </span>
    );
}

function percent(value: unknown, f: Formatters, t: TFunction): string {
    return typeof value === 'number' && Number.isFinite(value)
        ? f.formatPercent(value, { digits: 2 })
        : t('common.na');
}

/**
 * Desglose de la casilla 0588 por país (A15, criterio de Hacienda): para
 * cada país, el menor entre la retención con tope del convenio y el TME del
 * ahorro aplicado al dividendo ÍNTEGRO. Sin TME no se inventa el límite.
 */
function DoubleTaxationByCountry({ countries }: { countries: DataRecord[] }) {
    const t = useT();
    const f = useFormat();
    if (countries.length === 0) return null;
    return (
        <div className="mt-3 space-y-1 text-xs leading-5 text-gray-400">
            <InfoTip label={t('taxes.filing.doubleTaxation.listAria')}>
                <p>{t('taxes.filing.doubleTaxation.limitNote')}</p>
                {countries.some((c) => Number(c.excess_reclaimable_base ?? 0) > 0) ? <p>{t('taxes.filing.doubleTaxation.excessNote')}</p> : null}
            </InfoTip>
            <ul aria-label={t('taxes.filing.doubleTaxation.listAria')} className="space-y-1">
                {countries.map((c) => {
                    const tmeLimit = c.tme_limit_base == null
                        ? t('taxes.filing.doubleTaxation.tmeMissing')
                        : money(c.tme_limit_base, f, t);
                    const applied = c.limit_applied === 'bruto_x_tme'
                        ? t('taxes.filing.doubleTaxation.appliedGross')
                        : c.limit_applied === 'tope_convenio' ? t('taxes.filing.doubleTaxation.appliedTreaty') : '';
                    // Lo retenido por encima del tope del convenio NO cabe en
                    // la 0588: se recupera en la Hacienda del país de origen.
                    // Se muestra como «a reclamar en origen», nunca sumado a
                    // la deducción.
                    const excessAmount = Number(c.excess_reclaimable_base ?? 0);
                    const excess = excessAmount > 0
                        ? t('taxes.filing.doubleTaxation.excessReclaimable', { excess: money(excessAmount, f, t) })
                        : '';
                    return (
                        <li key={String(c.country)}>
                            {t('taxes.filing.doubleTaxation.row', {
                                country: String(c.country),
                                gross: money(c.gross_base, f, t),
                                withheld: money(c.withheld_base, f, t),
                                rate: percent(c.treaty_rate, f, t),
                                cap: money(c.treaty_cap_base, f, t),
                                tme: tmeLimit,
                                deduction: c.deduction_base == null ? t('common.na') : money(c.deduction_base, f, t),
                                applied,
                                excess,
                            })}
                        </li>
                    );
                })}
            </ul>
        </div>
    );
}

function WarningList({ items }: { items: string[] }) {
    const locale = useLocale();
    if (items.length === 0) return null;
    return (
        <ul className="mt-3 space-y-1 text-xs leading-5 text-gray-300/80">
            {items.map((item) => (
                <li key={item} className="flex gap-2">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{taxText(item, locale)}</span>
                </li>
            ))}
        </ul>
    );
}

export function FilingSection({ filing, year, dividends = [], realized = [], onPreview, onReset }: {
    filing: DataRecord | null;
    year: number;
    dividends?: DataRecord[];
    realized?: DataRecord[];
    onPreview: (report: DataRecord) => void;
    onReset: () => void;
}) {
    const t = useT();
    const locale = useLocale();
    const f = useFormat();
    if (!filing) return (
        <Section title={t('taxes.filing.title')} description={t('taxes.filing.descHelp')}
            icon={<Landmark className="h-5 w-5 text-teal-400" />}>
            <p className="text-sm text-gray-400">{t('taxes.filing.ndGenerate')}</p>
        </Section>
    );
    if (filing.available === false) {
        return (
            <Section
                title={t('taxes.filing.title')}
                description={t('taxes.filing.descBoxes')}
                icon={<Landmark className="h-5 w-5 text-teal-400" />}
            >
                {/* El backend explica el bloqueo (hoy: la cartera no usa EUR
                    como divisa base). El texto de reserva NO dice «no
                    disponible»: dice qué se necesita para que se pueda calcular. */}
                <p className="text-sm text-gray-400">
                    {typeof filing.reason === 'string' && filing.reason
                        ? taxText(filing.reason, locale)
                        : t('taxes.filing.fallbackReason')}
                </p>
            </Section>
        );
    }
    const casillas = (filing.casillas ?? {}) as DataRecord;
    if (casillas.available === false) {
        return (
            <Section
                title={t('taxes.filing.title')}
                description={t('taxes.filing.descBoxes')}
                icon={<Landmark className="h-5 w-5 text-teal-400" />}
            >
                <p className="text-sm text-gray-400">
                    {typeof casillas.unavailable_reason === 'string' && casillas.unavailable_reason
                        ? taxText(casillas.unavailable_reason, locale)
                        : t('taxes.filing.fallbackBoxes')}
                </p>
            </Section>
        );
    }
    if (filing.available !== true || casillas.available !== true) return (
        <Section title={t('taxes.filing.title')} description={t('taxes.filing.descHelp')}
            icon={<Landmark className="h-5 w-5 text-teal-400" />}>
            <p className="text-sm text-gray-400">{t('taxes.filing.ndUnconfirmed')}</p>
        </Section>
    );
    const acciones = (casillas.acciones_negociadas ?? {}) as DataRecord;
    const etf = (casillas.etf_iic_75_3_j ?? {}) as DataRecord;
    const kindUnknown = Array.isArray(casillas.kind_unknown_tickers) ? casillas.kind_unknown_tickers as string[] : [];
    const dividendos = (casillas.dividendos ?? {}) as DataRecord;
    const dt = (filing.double_taxation ?? {}) as DataRecord;
    const lc = (filing.loss_compensation ?? {}) as DataRecord;
    const intereses = (filing.intereses ?? {}) as {
        received?: { amount_base?: number | null };
        margin_interest_paid?: { amount_base?: number | null };
    };
    const manualReview = Array.isArray(dt.manual_review) ? dt.manual_review as DataRecord[] : [];
    const specialTickers = Array.isArray(dividendos.special_payment_tickers)
        ? dividendos.special_payment_tickers as string[]
        : [];
    const warnings: string[] = [
        ...manualReview.map((item) => `${taxText(String(item.ticker ?? ''), locale)}: ${taxText(String(item.reason ?? ''), locale)}`),
        ...(specialTickers.length > 0
            ? [t('taxes.filing.specialPayments', { tickers: specialTickers.join(', ') })]
            : []),
    ];
    const spanishWithholding = (dt.spanish_withholding_base as DataRecord | undefined)?.amount;
    const interestAmount = intereses.received?.amount_base;
    return (
        <Section
            title={t('taxes.filing.title')}
            description={t('taxes.filing.descBoxesFull')}
            icon={<Landmark className="h-5 w-5 text-teal-400" />}
        >
            <div className="grid gap-3">
                <CasillaGroup title={t('taxes.filing.sectionGainsTitle')}>
                    <Row
                        label={t('taxes.filing.row0328')}
                        value={money(acciones['0328_transmision_global'], f, t)}
                        copyValue={acciones['0328_transmision_global']}
                    />
                    <Row
                        label={t('taxes.filing.row0331')}
                        value={money(acciones['0331_adquisicion_global'], f, t)}
                        copyValue={acciones['0331_adquisicion_global']}
                    />
                    <Row
                        label={t('taxes.filing.row0339')}
                        value={money(acciones['0339_suma_ganancias'], f, t)}
                        copyValue={acciones['0339_suma_ganancias']}
                    />
                    <Row
                        label={t('taxes.filing.row0340')}
                        value={money(acciones['0340_suma_perdidas'], f, t)}
                        copyValue={acciones['0340_suma_perdidas']}
                    />
                </CasillaGroup>

                {(Array.isArray(etf.rows) && etf.rows.length > 0) && (
                <CasillaGroup title={t('taxes.filing.sectionEtfTitle')}>
                    <Row label={t('taxes.filing.row2227')} value={money(etf['2227_transmision_global'], f, t)} copyValue={etf['2227_transmision_global']} />
                    <Row label={t('taxes.filing.row2229')} value={money(etf['2229_adquisicion_global'], f, t)} copyValue={etf['2229_adquisicion_global']} />
                    <Row label={t('taxes.filing.row2235')} value={money(etf['2235_suma_ganancias'], f, t)} copyValue={etf['2235_suma_ganancias']} />
                    <Row label={t('taxes.filing.row2236')} value={money(etf['2236_suma_perdidas'], f, t)} copyValue={etf['2236_suma_perdidas']} />
                </CasillaGroup>
                )}

                <CasillaGroup title={t('taxes.filing.sectionIncomeTitle')}>
                    <Row
                        label={t('taxes.filing.row0029')}
                        value={money(dividendos['0029_ingresos_integros'], f, t)}
                        copyValue={dividendos['0029_ingresos_integros']}
                    />
                    <Row
                        label={t('taxes.filing.row0027')}
                        value={
                            interestAmount == null
                                ? t('taxes.filing.row0027NoData')
                                : money(interestAmount, f, t)
                        }
                        copyValue={interestAmount}
                    />
                    {Number(intereses.margin_interest_paid?.amount_base ?? 0) > 0 && (
                        <Row
                            label={t('taxes.filing.marginInterest')}
                            value={`${money(intereses.margin_interest_paid?.amount_base, f, t)} · ${t('taxes.filing.marginInterestNote')}`}
                        />
                    )}
                </CasillaGroup>

                <CasillaGroup title={t('taxes.filing.sectionDeductionsTitle')}>
                    <Row
                        label={t('taxes.filing.row0597')}
                        value={
                            spanishWithholding == null
                                ? t('taxes.filing.row0597NoData')
                                : money(spanishWithholding, f, t)
                        }
                        copyValue={spanishWithholding}
                    />
                    <Row
                        label={t('taxes.filing.row0588')}
                        value={
                            dt.status === 'pendiente_tme'
                                ? t('taxes.filing.row0588Pending')
                                : money(dt.total_deduction_base, f, t)
                        }
                        copyValue={dt.status === 'pendiente_tme' ? undefined : dt.total_deduction_base}
                    />
                    {lc && Object.keys(lc).length > 0 && (
                        <Row
                            label={t('taxes.filing.lossComp')}
                            value={
                                lc.estimativo === true
                                    ? t('taxes.filing.lossCompEstimative', { amount: money(lc.remaining_to_carry_base, f, t) })
                                    : t('taxes.filing.lossCompApplied', { gains: money(lc.applied_to_gains_total_base, f, t), income: money(lc.applied_to_income_total_base, f, t) })
                            }
                        />
                    )}
                    {Array.isArray(lc.prior_losses) ? (lc.prior_losses as DataRecord[])
                        .filter((i) => typeof i.remaining_base === 'number' && i.remaining_base > 0)
                        .map((i) => (
                            <Row
                                key={String(i.year)}
                                label={t('taxes.filing.lossCompYear', {
                                    year: String(i.year),
                                    amount: money(i.remaining_base, f, t),
                                })}
                                value={i.expires_this_year === true
                                    ? t('taxes.filing.lossCompExpires', { year: String(i.last_usable_year) })
                                    : t('taxes.filing.lossCompUntil', { year: String(i.last_usable_year) })}
                            />
                        )) : null}
                </CasillaGroup>
            </div>
            <DoubleTaxationByCountry countries={Array.isArray(dt.countries) ? dt.countries as DataRecord[] : []} />
            {dt.partial === true && <p className="mt-2 text-xs text-gray-400">{t('taxes.filing.partialNote')}</p>}
            {typeof filing.tme_percent_manual === 'number' && <Row label={t('taxes.filing.tmeManual')} value={f.formatPercent(filing.tme_percent_manual, { fromRatio: false, digits: 2 })} />}
            <TmePreviewForm key={filingSectionKey('tme-preview', year)} year={year} onPreview={onPreview} onReset={onReset} />
            <CollapsibleBreakdownTables
                key={filingSectionKey('breakdown-tables', year)}
                dividends={dividends}
                realized={realized}
            />
            <SaleCasillas key={filingSectionKey('sale-casillas', year)} rows={Array.isArray(acciones.rows) ? acciones.rows as DataRecord[] : []} />
            {kindUnknown.length > 0 && <p className="mt-2 text-xs text-gray-400">{t('taxes.filing.kindUnknown', { tickers: kindUnknown.join(', ') })}</p>}
            <WarningList items={warnings} />
        </Section>
    );
}

function formatNativeMoney(value: unknown, currency: unknown, f: Formatters, t: TFunction): string {
    if (value === null || value === undefined) return t('common.na');
    // Importe en divisa nativa: sin divisa válida no se etiqueta como EUR
    // (mezclaría un importe USD con la base fiscal). N/D, no una divisa
    // supuesta; las casillas *_base sí son EUR por definición del IRPF.
    const raw = typeof currency === 'string' ? currency.trim() : '';
    const code = ['GBp', 'GBX', 'GBx', 'ZAc', 'ILa'].includes(raw) ? raw : raw.toUpperCase();
    if (!isValidCurrencyCode(code)) return t('common.na');
    return f.formatMoney(value as number | string, code);
}

function CollapsibleBreakdownTables({ dividends, realized }: { dividends: DataRecord[]; realized: DataRecord[] }) {
    const t = useT();
    const f = useFormat();
    const [showDividends, setShowDividends] = useState(false);
    const [showRealized, setShowRealized] = useState(false);

    if (dividends.length === 0 && realized.length === 0) return null;

    return (
        <div className="mt-4 space-y-3 border-t border-gray-800 pt-4">
            {dividends.length > 0 && (
                <div className="rounded-lg border border-gray-700/50 bg-surface-2/30">
                    <button
                        type="button"
                        aria-expanded={showDividends}
                        onClick={() => setShowDividends((open) => !open)}
                        className="flex min-h-12 w-full items-center justify-between gap-2 px-3.5 py-2 text-left text-sm font-medium text-gray-200 transition hover:text-teal-300 focus-visible:outline-2 focus-visible:outline-teal-400"
                    >
                        <span>{t('taxes.filing.dividendsTableToggle', { count: dividends.length })}</span>
                        {showDividends ? (
                            <ChevronDown className="h-4 w-4 text-gray-400" aria-hidden="true" />
                        ) : (
                            <ChevronRight className="h-4 w-4 text-gray-400" aria-hidden="true" />
                        )}
                    </button>
                    {showDividends && (
                        <div className="scroll-affordance-x overflow-x-visible border-t border-gray-700/50 px-3.5 py-2.5" role="region" tabIndex={0} aria-label={t('taxes.filing.dividendsTableToggle', { count: dividends.length })}>
                            <table className="w-full min-w-0 text-left text-xs">
                                <thead>
                                    <tr className="border-b border-gray-700/60 text-gray-400">
                                        <th scope="col" className="py-2 pr-3 font-semibold">{t('taxes.filing.colTicker')}</th>
                                        <th scope="col" className="py-2 pr-3 font-semibold">{t('taxes.filing.colCurrency')}</th>
                                        <th scope="col" className="py-2 pr-3 text-right font-semibold">{t('taxes.filing.colGrossNative')}</th>
                                        <th scope="col" className="py-2 pr-3 text-right font-semibold">{t('taxes.filing.colGrossEur')}</th>
                                        <th scope="col" className="py-2 pr-3 text-right font-semibold">{t('taxes.filing.colWithheldEur')}</th>
                                        <th scope="col" className="py-2 text-right font-semibold">{t('taxes.filing.colStatus')}</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {dividends.map((row, idx) => {
                                        const incomplete = Boolean(row.missing_fx || row.ambiguous_cash);
                                        return (
                                            <tr key={`${String(row.ticker ?? idx)}-${idx}`} className="border-b border-gray-800/60 last:border-0">
                                                <td className="py-2 pr-3 font-medium text-gray-100">{String(row.ticker ?? t('common.na'))}</td>
                                                <td className="py-2 pr-3 text-gray-400">{String(row.currency ?? t('common.na'))}</td>
                                                <td className="py-2 pr-3 text-right tabular-nums text-gray-200">{formatNativeMoney(row.dividends_native, row.currency, f, t)}</td>
                                                <td className="py-2 pr-3 text-right tabular-nums text-gray-100">{money(row.dividends_base, f, t)}</td>
                                                <td className="py-2 pr-3 text-right tabular-nums text-gray-200">{money(row.withholding_base, f, t)}</td>
                                                <td className={`py-2 text-right font-medium ${incomplete ? 'text-gray-400' : 'text-teal-300'}`}>
                                                    {incomplete ? t('taxes.filing.statusIncomplete') : t('taxes.filing.statusComplete')}
                                                </td>
                                            </tr>
                                        );
                                    })}
                                </tbody>
                            </table>
                        </div>
                    )}
                </div>
            )}

            {realized.length > 0 && (
                <div className="rounded-lg border border-gray-700/50 bg-surface-2/30">
                    <button
                        type="button"
                        aria-expanded={showRealized}
                        onClick={() => setShowRealized((open) => !open)}
                        className="flex min-h-12 w-full items-center justify-between gap-2 px-3.5 py-2 text-left text-sm font-medium text-gray-200 transition hover:text-teal-300 focus-visible:outline-2 focus-visible:outline-teal-400"
                    >
                        <span>{t('taxes.filing.realizedTableToggle', { count: realized.length })}</span>
                        {showRealized ? (
                            <ChevronDown className="h-4 w-4 text-gray-400" aria-hidden="true" />
                        ) : (
                            <ChevronRight className="h-4 w-4 text-gray-400" aria-hidden="true" />
                        )}
                    </button>
                    {showRealized && (
                        <div className="scroll-affordance-x overflow-x-visible border-t border-gray-700/50 px-3.5 py-2.5" role="region" tabIndex={0} aria-label={t('taxes.filing.realizedTableToggle', { count: realized.length })}>
                            <table className="w-full min-w-0 text-left text-xs">
                                <thead>
                                    <tr className="border-b border-gray-700/60 text-gray-400">
                                        <th scope="col" className="py-2 pr-3 font-semibold">{t('taxes.filing.colTicker')}</th>
                                        <th scope="col" className="py-2 pr-3 font-semibold">{t('taxes.filing.colCurrency')}</th>
                                        <th scope="col" className="py-2 pr-3 text-right font-semibold">{t('taxes.filing.colSalesCount')}</th>
                                        <th scope="col" className="py-2 pr-3 text-right font-semibold">{t('taxes.filing.colProceedsNative')}</th>
                                        <th scope="col" className="py-2 pr-3 text-right font-semibold">{t('taxes.filing.colCostNative')}</th>
                                        <th scope="col" className="py-2 pr-3 text-right font-semibold">{t('taxes.filing.colGainEur')}</th>
                                        <th scope="col" className="py-2 text-right font-semibold">{t('taxes.filing.colBlockedEur')}</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {realized.map((row, idx) => (
                                        <tr key={`${String(row.ticker ?? idx)}-${idx}`} className="border-b border-gray-800/60 last:border-0">
                                            <td className="py-2 pr-3 font-medium text-gray-100">{String(row.ticker ?? t('common.na'))}</td>
                                            <td className="py-2 pr-3 text-gray-400">{String(row.currency ?? t('common.na'))}</td>
                                            <td className="py-2 pr-3 text-right tabular-nums text-gray-300">{String(row.sale_count ?? 0)}</td>
                                            <td className="py-2 pr-3 text-right tabular-nums text-gray-200">{formatNativeMoney(row.proceeds_native, row.currency, f, t)}</td>
                                            <td className="py-2 pr-3 text-right tabular-nums text-gray-200">{formatNativeMoney(row.cost_native, row.currency, f, t)}</td>
                                            <td className="py-2 pr-3 text-right tabular-nums font-medium text-gray-100">{money(row.gain_base, f, t)}</td>
                                            <td className="py-2 text-right tabular-nums text-gray-300">{money(row.blocked_loss_base, f, t)}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}

function SaleCasillas({ rows }: { rows: DataRecord[] }) {
    const t = useT();
    const f = useFormat();
    const [page, setPage] = useState(0);
    const pages = Math.max(1, Math.ceil(rows.length / 10));
    const current = Math.min(page, pages - 1);
    return <div className="mt-4 space-y-2">
        <RecordList key={current} title={t('taxes.filing.saleCasillasTitle')} records={rows.slice(current * 10, (current + 1) * 10)}
            fetchRecords={async () => rows.slice(current * 10, (current + 1) * 10)}
            columns={['ticker', 'date', 'transmission_base', 'acquisition_base', 'gain_base']}
            columnLabels={{ ticker: t('taxes.filing.colValor'), date: t('taxes.filing.colFecha'), transmission_base: t('taxes.filing.colTransmission'), acquisition_base: t('taxes.filing.colAcquisition'), gain_base: t('taxes.filing.colGain') }}
            formatColumns={{ date: (value) => typeof value === 'string' ? f.formatUserDate(value) : t('common.na'),
                transmission_base: (value) => money(value, f, t), acquisition_base: (value) => money(value, f, t), gain_base: (value) => money(value, f, t) }}
            emptyMessage={t('taxes.filing.emptySales')} />
        {pages > 1 && <nav aria-label={t('taxes.filing.navAria')} className="flex items-center justify-between gap-2">
            <Button type="button" size="sm" variant="outline" disabled={current === 0} onClick={() => setPage(current - 1)}>{t('taxes.filing.prev')}</Button>
            <span className="text-xs text-gray-400">{current + 1} / {pages} · {t('taxes.filing.sales', { n: rows.length })}</span>
            <Button type="button" size="sm" variant="outline" disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}>{t('taxes.filing.next')}</Button>
        </nav>}
    </div>;
}

const CATEGORY_LABEL_KEYS: Record<string, Parameters<TFunction>[0]> = {
    valores: 'taxes.modelo720.categoryValores',
    cuentas: 'taxes.modelo720.categoryCuentas',
    inmuebles: 'taxes.modelo720.categoryInmuebles',
};

export function Modelo720Section({ thresholds, file720, unavailable }: {
    thresholds: DataRecord | null;
    file720: DataRecord | null;
    unavailable?: boolean;
}) {
    const t = useT();
    const locale = useLocale();
    const f = useFormat();
    if (!thresholds) {
        if (!unavailable) return null;
        return (
            <Section
                title={t('taxes.modelo720.title')}
                description={t('taxes.modelo720.descCheck')}
                icon={<Landmark className="h-5 w-5 text-teal-400" />}
            >
                <p className="text-sm text-gray-300/80">
                    {t('taxes.modelo720.unavailable')}
                </p>
            </Section>
        );
    }
    const categories = (thresholds.categories ?? {}) as DataRecord;
    const missingIsin = ((categories.valores as DataRecord | undefined)?.missing_isin ?? []) as string[];
    const foreignUnverified = (thresholds.foreign_unverified ?? []) as DataRecord[];
    const shortPositions = (thresholds.short_positions ?? []) as DataRecord[];
    const unvalued = (thresholds.unvalued ?? []) as DataRecord[];
    const zeroBalance = (thresholds.zero_balance_accounts ?? []) as DataRecord[];
    // El generador devuelve el contenido del fichero junto al recuento de
    // registros: la descarga es del contenido real, no de una reconstrucción.
    const content720 =
        typeof file720?.content === 'string' && file720.content.length > 0 ? file720.content : null;
    const fiscalYear = thresholds.fiscal_year;
    const file720Name = `modelo720-${typeof fiscalYear === 'number' ? String(fiscalYear) : 'ejercicio'}.720`;
    const warnings: string[] = [
        ...(missingIsin.length > 0 ? [t('taxes.modelo720.missingIsin', { tickers: missingIsin.join(', ') })] : []),
        ...foreignUnverified.map((item) => `${taxText(String(item.ticker ?? ''), locale)}: ${taxText(String(item.reason ?? ''), locale)}`),
        ...shortPositions.map((item) => `${taxText(String(item.ticker ?? ''), locale)}: ${t('taxes.modelo720.shortPosition')}`),
        ...unvalued.map((item) => `${taxText(String(item.ticker ?? ''), locale)}: ${taxText(String(item.reason ?? ''), locale)}`),
        // A17: una cuenta a 0 a 31/12 que no entra en el total se nombra con su motivo.
        ...zeroBalance.map((item) => `${taxText(String(item.account ?? item.ticker ?? ''), locale)}: ${taxText(String(item.reason ?? ''), locale)}`),
    ];
    return (
        <Section
            title={t('taxes.modelo720.title')}
            description={t('taxes.modelo720.descCheckFull')}
            icon={<Landmark className="h-5 w-5 text-teal-400" />}
        >
            <div className="grid gap-1">
                {(['valores', 'cuentas', 'inmuebles'] as const).map((key) => {
                    const category = categories[key] as DataRecord | undefined;
                    if (!category) return null;
                    return (
                        <div key={key} className="border-b border-gray-800/60 py-2 text-sm last:border-0">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="text-gray-400">{t(CATEGORY_LABEL_KEYS[key])}</span>
                                <span className="flex items-center gap-3">
                                    <span className="text-gray-200">{(category.status === 'desconocido' || category.status === 'no_evaluable') && !Number(category.total_base) ? t('common.na') : money(category.total_base, f, t)}</span>
                                    <Chip status={String(category.status ?? 'desconocido')} />
                                </span>
                            </div>
                            {/* As-of único por categoría: valoración a 31/12 y
                                fecha del snapshot que la sostiene (con su
                                antigüedad). Un «sin datos» sin estas fechas
                                no decía si falta el cierre o el snapshot. */}
                            {typeof category.valuation_date === 'string' && (
                                <p className="mt-0.5 text-xs tabular-nums text-gray-500">
                                    {t('taxes.modelo720.valuationDate', { date: f.formatUserDate(category.valuation_date) })}
                                    {' · '}
                                    {typeof category.snapshot_date === 'string'
                                        ? t('taxes.modelo720.snapshotDate', { date: f.formatUserDate(category.snapshot_date) })
                                        : t('taxes.modelo720.noSnapshot')}
                                    {typeof category.snapshot_lag_days === 'number' && category.snapshot_lag_days > 0
                                        ? ` (${t('taxes.modelo720.snapshotLag', { days: String(category.snapshot_lag_days) })})`
                                        : ''}
                                </p>
                            )}
                            {Array.isArray(category.reasons) && (category.reasons as string[]).length > 0 && (
                                <ul className="mt-1 space-y-0.5 text-xs leading-5 text-gray-500">
                                    {(category.reasons as string[]).map((reason) => (
                                        <li key={reason}>{taxText(reason, locale)}</li>
                                    ))}
                                </ul>
                            )}
                        </div>
                    );
                })}
            </div>
            {file720 && (
                <div className="mt-4 border-t border-gray-800 pt-4">
                    {file720.available === true ? (
                        <div className="space-y-3">
                            <p className="text-sm text-gray-400">
                                {t('taxes.modelo720.fileNote', {
                                    records: typeof file720.detail_records === 'number'
                                        ? f.formatCount(file720.detail_records, t('taxes.modelo720.recordUnit'), t('taxes.modelo720.recordUnitPlural'))
                                        : t('taxes.modelo720.recordsFallback', { n: String(file720.detail_records) }),
                                    length: typeof file720.record_length === 'number' ? t('taxes.modelo720.fileNoteLength', { n: String(file720.record_length) }) : '',
                                    encoding: typeof file720.encoding === 'string' ? t('taxes.modelo720.fileNoteEncoding', { encoding: file720.encoding }) : '',
                                })}
                            </p>
                            {content720 ? (
                                <Button
                                    size="sm"
                                    variant="outline"
                                    onClick={() => downloadFile720(content720, file720Name)}
                                    className="gap-2 border-teal-800 text-teal-300 hover:border-teal-600"
                                >
                                    <FileDown className="h-4 w-4" />
                                    {t('taxes.modelo720.download')}
                                </Button>
                            ) : (
                                <p className="text-sm text-gray-300/80">
                                    {t('taxes.modelo720.noContent', { count: String(file720.detail_records) })}
                                </p>
                            )}
                            {Array.isArray(file720.notas) && (file720.notas as string[]).length > 0 && (
                                <div>
                                    <p className="text-xs font-semibold uppercase text-gray-500">{t('taxes.modelo720.reviewTitle')}</p>
                                    <ul className="mt-1 space-y-1 text-xs leading-5 text-gray-400">
                                        {(file720.notas as string[]).map((nota, i) => (
                                            <li key={`nota-${i}`}>{taxText(nota, locale)}</li>
                                        ))}
                                    </ul>
                                </div>
                            )}
                            {Array.isArray(file720.excluded) && (file720.excluded as DataRecord[]).length > 0 && (
                                <div>
                                    <p className="text-xs font-semibold uppercase text-gray-500">{t('taxes.modelo720.excludedTitle')}</p>
                                    <ul className="mt-1 space-y-1 text-xs leading-5 text-gray-300/80">
                                        {(file720.excluded as DataRecord[]).map((item, i) => (
                                            <li key={`${String(item.ticker ?? 'item')}-${i}`}>
                                                {taxText(String(item.ticker ?? ''), locale)}: {taxText(String(item.reason ?? ''), locale)}
                                            </li>
                                        ))}
                                    </ul>
                                </div>
                            )}
                            {Array.isArray(file720.manual_review) && (file720.manual_review as DataRecord[]).length > 0 && (
                                <div>
                                    <p className="text-xs font-semibold uppercase text-gray-500">{t('taxes.modelo720.manualReviewTitle')}</p>
                                    <ul className="mt-1 space-y-1 text-xs leading-5 text-gray-300/80">
                                        {(file720.manual_review as DataRecord[]).map((item, i) => (
                                            <li key={`${String(item.ticker ?? 'item')}-${i}`}>
                                                {taxText(String(item.ticker ?? ''), locale)}: {taxText(String(item.reason ?? ''), locale)}
                                            </li>
                                        ))}
                                    </ul>
                                </div>
                            )}
                        </div>
                    ) : (
                        <p className="text-sm text-gray-400">
                            {typeof file720.reason === 'string' && file720.reason
                                ? taxText(file720.reason, locale)
                                : t('taxes.modelo720.noFileReason')}
                            {' '}
                            <Link className="inline-flex min-h-12 items-center text-teal-300 underline underline-offset-2 sm:min-h-0" href="/settings/fiscalidad">
                                {t('taxes.modelo720.completeData')}
                            </Link>
                        </p>
                    )}
                </div>
            )}
            <WarningList items={warnings} />
        </Section>
    );
}
