import { formatMoney } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { washSaleRuleText } from '@/lib/taxes/wash-sale-rule';

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec => (v && typeof v === 'object' ? (v as Rec) : {});
const list = (v: unknown): Rec[] => (Array.isArray(v) ? (v as Rec[]) : []);
const cell = (v: unknown) => String(v ?? '').replace(/\|/g, '/').replace(/\s+/g, ' ').trim();

export const AEAT_SOURCES = [
    'https://sede.agenciatributaria.gob.es/Sede/Ayuda/25Manual/100.html',
    'https://sede.agenciatributaria.gob.es/Sede/ayuda/manuales-videos-folletos/manuales-ayuda-presentacion/irpf-2025/7-cumplimentacion-irpf/7_6-ganancias-perdidas-patrimoniales/7_6_6-cumplimentacion/7_6_6_2-apartado-f2.html',
    'https://sede.agenciatributaria.gob.es/Sede/procedimientos/G229.shtml',
] as const;

/**
 * Informe fiscal en Markdown para el PDF del usuario/gestor: SOLO cifras que
 * el informe ya calcula. Lo que falta o no cuadra se lista como aviso, nunca
 * se rellena. No es asesoramiento fiscal ni una declaración presentada.
 */
export function buildTaxReportMarkdown(report: Rec, year: number, locale: Locale = 'es'): string {
    const t = createTranslator(locale);
    const ND = t('common.na');
    const money = (v: unknown) => formatMoney(typeof v === 'number' ? v : null, 'EUR', {}, ND, locale).replace(/ /g, ' ');
    const summary = rec(report.summary);
    const filing = rec(report.filing);
    const casillas = rec(filing.casillas);
    const acciones = rec(casillas.acciones_negociadas);
    const etf = rec(casillas.etf_iic_75_3_j);
    const dividendos = rec(casillas.dividendos);
    const dt = rec(filing.double_taxation);
    const intereses = rec(rec(filing.intereses).received);
    const lines: string[] = [
        `# ${t('taxes.pdf.title', { year })}`,
        '',
        `> ${t('taxes.pdf.disclaimer')}`,
        '',
        `## ${t('taxes.pdf.summaryTitle')}`,
        '',
        `| ${t('taxes.pdf.colConcept')} | EUR |`,
        '|---|---|',
        `| ${t('taxes.pdf.dividendsGross')} | ${money(summary.total_dividends_base)} |`,
        `| ${t('taxes.pdf.withholding')} | ${money(summary.total_withholding_base)} |`,
        `| ${t('taxes.pdf.realized')} | ${money(summary.total_realized_gain_base)} |`,
        `| ${t('taxes.pdf.blocked')} | ${money(summary.total_blocked_loss_base)} |`,
        `| ${t('taxes.labels.washSaleRule')} | ${washSaleRuleText(summary.wash_sale_rule, summary.wash_sale_pending_classification, t)} |`,
        '',
        `## ${t('taxes.pdf.boxesTitle')}`,
        '',
    ];
    if (filing.available !== true || casillas.available !== true) {
        lines.push(cell(casillas.unavailable_reason ?? filing.reason ?? t('taxes.pdf.boxesUnavailable')), '');
    } else {
        lines.push(`| ${t('taxes.pdf.colBox')} | EUR |`, '|---|---|');
        const box = (label: string, v: unknown) => lines.push(`| ${label} | ${money(v)} |`);
        box('0328', acciones['0328_transmision_global']);
        box('0331', acciones['0331_adquisicion_global']);
        box('0339', acciones['0339_suma_ganancias']);
        box('0340', acciones['0340_suma_perdidas']);
        if (list(etf.rows).length > 0) {
            box('2227 (ETF)', etf['2227_transmision_global']);
            box('2229 (ETF)', etf['2229_adquisicion_global']);
            box('2235 (ETF)', etf['2235_suma_ganancias']);
            box('2236 (ETF)', etf['2236_suma_perdidas']);
        }
        box('0029', dividendos['0029_ingresos_integros']);
        box('0027', intereses.amount_base);
        box('0597', rec(dt.spanish_withholding_base).amount);
        box('0588', dt.status === 'pendiente_tme' ? null : dt.total_deduction_base);
        lines.push('', t('taxes.pdf.boxesBasis'), '');
    }
    const sales = [...list(acciones.rows), ...list(etf.rows)];
    if (sales.length > 0) {
        lines.push(`## ${t('taxes.pdf.salesTitle')}`, '',
            `| ${t('taxes.pdf.colTicker')} | ${t('taxes.pdf.colDate')} | ${t('taxes.pdf.colDisposal')} | ${t('taxes.pdf.colAcquisition')} | ${t('taxes.pdf.colResult')} |`,
            '|---|---|---|---|---|');
        for (const r of sales) {
            lines.push(`| ${cell(r.ticker)} | ${cell(r.date)} | ${money(r.transmission_base)} | ${money(r.acquisition_base)} | ${money(r.gain_base)} |`);
        }
        lines.push('');
    }
    const divs = list(report.dividends);
    if (divs.length > 0) {
        lines.push(`## ${t('taxes.pdf.dividendsTitle')}`, '',
            `| ${t('taxes.pdf.colTicker')} | ${t('taxes.pdf.dividendsGross')} | ${t('taxes.pdf.withholding')} |`,
            '|---|---|---|');
        for (const d of divs) {
            lines.push(`| ${cell(d.ticker)} | ${money(d.dividends_base)} | ${money(d.withholding_base)} |`);
        }
        lines.push('');
    }
    const warnings: string[] = [];
    if (summary.incomplete_fx === true) warnings.push(t('taxes.pdf.warnFx'));
    if (summary.manual_review === true) warnings.push(t('taxes.pdf.warnManual'));
    for (const key of ['over_sell', 'cost_unknown', 'cancelled_lot', 'missing_fx', 'ambiguous_cash', 'unattributed_tickers']) {
        const v = summary[key];
        if (Array.isArray(v) && v.length > 0) warnings.push(`${key}: ${v.map(cell).join(', ')}`);
    }
    const kindUnknown = casillas.kind_unknown_tickers;
    if (Array.isArray(kindUnknown) && kindUnknown.length > 0) {
        warnings.push(t('taxes.filing.kindUnknown', { tickers: kindUnknown.map(cell).join(', ') }));
    }
    for (const item of list(dt.manual_review)) {
        warnings.push(`${cell(item.ticker ?? item.country)}: ${cell(item.reason)}`);
    }
    if (rec(report.versioning).stale === true) warnings.push(t('taxes.pdf.warnStale'));
    lines.push(`## ${t('taxes.pdf.warningsTitle')}`, '');
    lines.push(...(warnings.length > 0 ? warnings.map((w) => `- ${w}`) : [`- ${t('taxes.pdf.noWarnings')}`]), '');
    lines.push(`## ${t('taxes.pdf.notCoveredTitle')}`, '', t('taxes.pdf.notCovered'), '');
    lines.push(`## ${t('taxes.pdf.sourcesTitle')}`, '', ...AEAT_SOURCES.map((u) => `- ${u}`), '');
    return lines.join('\n');
}
