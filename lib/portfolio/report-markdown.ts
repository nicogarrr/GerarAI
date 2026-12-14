import { formatDate, formatMoney, formatNumber, formatPercent } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import type { PortfolioHolding, PortfolioSummary, PortfolioTearsheet } from '@/lib/actions/portfolio.actions';

/**
 * Informe de cartera: Markdown con SOLO datos que la cartera ya calcula
 * (mismo resumen que la pantalla). Lo que falta se escribe «N/D» con su
 * motivo; nunca se rellena ni se estima. El PDF lo maqueta buildMemoPdf.
 */

/** Mismo mínimo que la pantalla (30). Constante propia: no se comparte con #6870 hasta que ese PR entre en main.
 * Sirve para mostrar Sharpe y caída máxima. */
export const MIN_SESSIONS_FOR_RISK_METRICS = 30;

const cell = (text: string) => text.replace(/\|/g, '/').replace(/\s+/g, ' ').trim();

/** Misma regla que la tabla de posiciones: G/P solo con coste y conversión conocidos. */
function gainKnown(h: PortfolioHolding): boolean {
    const estimatedFromSale = h.pnlBasis === 'last_sell';
    return !h.fxMissing && (!h.quoteMissing || estimatedFromSale) && h.cost !== null && h.cost > 0 && h.gain !== null && Number.isFinite(h.gain) && h.gainPercent !== null && Number.isFinite(h.gainPercent);
}

export function buildPortfolioReportMarkdown(
    summary: PortfolioSummary,
    tearsheet: PortfolioTearsheet | null,
    generatedAt: Date,
    locale: Locale = 'es',
): string {
    const t = createTranslator(locale);
    const ND = t('common.na');
    const base = summary.baseCurrency;
    const money = (v: number | null | undefined, cur = base) => formatMoney(v ?? null, cur, {}, ND, locale);
    // Precio en divisa nativa sin símbolo: la divisa va en su propia columna (el símbolo se partía en la celda).
    const price = (v: number | null) => formatNumber(v, { minimumFractionDigits: 2, maximumFractionDigits: 4 }, ND, locale);
    const date = (v: string | null | undefined) => (v ? formatDate(v, undefined, ND, locale) : ND);
    const signedPct = (v: number | null) => formatPercent(v, { fromRatio: false, digits: 2, signDisplay: 'always' }, ND, locale);
    // Sin espacio duro dentro de la celda: el maquetador reparte columnas por palabra y partía «+50,00 %» en dos líneas.
    const row = (cells: string[]) => `| ${cells.map((c) => c.replace(/\u00a0/g, '')).join(' | ')} |`;
    const header = (cells: string[]) => [row(cells), row(cells.map(() => '---')).replace(/ /g, '')];
    const lines: string[] = [];

    function holdingNote(h: PortfolioHolding): string {
        if (h.valuationHold) return t('portfolio.report.pdf.noteHold', { reason: h.valuationHold.reason });
        if (h.fxMissing) return t('portfolio.report.pdf.noteFx');
        if (h.quoteMissing && h.pnlBasis === 'last_sell') return t('portfolio.report.pdf.noteLastSell');
        if (h.quoteMissing) return t('portfolio.report.pdf.noteNoQuote');
        if (h.costReviewMessage) return t('portfolio.report.pdf.noteCostReview');
        return '';
    }

    lines.push(`# ${t('portfolio.report.pdf.title')}`, '');
    lines.push(t('portfolio.report.pdf.generated', {
        date: formatDate(generatedAt, { day: 'numeric', month: 'long', year: 'numeric' }, ND, locale),
        currency: base,
    }), '');
    lines.push(`> ${t('portfolio.report.pdf.disclaimer')}`, '');

    const noPositions = summary.holdings.length === 0;
    const noReturn = noPositions || summary.totalCost === null || summary.totalCost <= 0;
    lines.push(`## ${t('portfolio.report.pdf.summaryTitle')}`, '');
    lines.push(...header([t('portfolio.report.pdf.concept'), t('portfolio.report.pdf.value')]));
    lines.push(row([t('portfolio.report.pdf.totalValue'), money(summary.totalValue)]));
    lines.push(row([t('portfolio.report.pdf.equity'), money(summary.equityValue)]));
    lines.push(row([t('portfolio.report.pdf.cash'), money(summary.cash)]));
    if (summary.marginDebt) lines.push(row([t('portfolio.report.pdf.marginDebt'), money(summary.marginDebt)]));
    lines.push(row([t('portfolio.report.pdf.cost'), noPositions ? ND : money(summary.totalCost)]));
    lines.push(row([t('portfolio.report.pdf.gain'), noReturn ? ND : money(summary.totalGain)]));
    lines.push(row([t('portfolio.report.pdf.return'), noReturn ? ND : signedPct(summary.totalGainPercent)]));
    lines.push(row([
        t('portfolio.report.pdf.valuedAt'),
        summary.valuedAt ? formatDate(summary.valuedAt, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }, ND, locale) : ND,
    ]));
    lines.push(row([t('portfolio.report.pdf.positionsAsOf'), date(summary.positionsAsOf)]));
    lines.push(row([t('portfolio.report.pdf.cashAsOf'), date(summary.cashAsOf)]), '');
    if (summary.totalsExcluded) lines.push(`- ${t('portfolio.report.pdf.excluded', { count: summary.totalsExcluded, currency: base })}`);
    if (summary.valuationDatesDiffer) lines.push(`- ${t('portfolio.report.pdf.datesDiffer')}`);
    if (summary.status !== 'ok') lines.push(`- ${t('portfolio.report.pdf.incomplete')}`);
    lines.push('');

    lines.push(`## ${t('portfolio.report.pdf.positionsTitle')}`, '');
    if (noPositions) {
        lines.push(t('portfolio.report.pdf.noPositions'));
    } else {
        lines.push(...header([
            t('portfolio.report.pdf.colSymbol'), t('portfolio.report.pdf.colQuantity'), t('portfolio.report.pdf.colAvgCost'), t('portfolio.report.pdf.colPrice'),
            t('portfolio.report.pdf.colCurrency'), t('portfolio.report.pdf.colValue'), t('portfolio.report.pdf.colGain'), t('portfolio.report.pdf.colGainPct'), t('portfolio.report.pdf.colNote'),
        ]));
        for (const h of summary.holdings) {
            const known = gainKnown(h);
            lines.push(row([
                cell(h.symbol),
                formatNumber(h.quantity, { maximumFractionDigits: 4 }, ND, locale),
                price(h.avgPrice),
                h.currentPrice === null ? ND : price(h.currentPrice),
                cell(h.nativeCurrency),
                h.valueMissing || h.valuationHold ? ND : money(h.value),
                known ? money(h.gain) : ND,
                known ? signedPct(h.gainPercent) : ND,
                cell(holdingNote(h)),
            ]));
        }
        lines.push('', t('portfolio.report.pdf.positionsFootnote', { currency: base }));
    }
    lines.push('');

    if (summary.fxRates?.length) {
        lines.push(`## ${t('portfolio.report.pdf.fxTitle')}`, '');
        lines.push(...header([t('portfolio.report.pdf.colCurrency'), t('portfolio.report.pdf.colRate'), t('portfolio.report.pdf.colDate'), t('portfolio.report.pdf.colScope')]));
        for (const r of summary.fxRates) {
            lines.push(row([
                cell(r.currency),
                formatNumber(r.rate, { maximumFractionDigits: 6 }, ND, locale),
                date(r.as_of),
                t(r.scope === 'cash' ? 'portfolio.report.pdf.scopeCash' : 'portfolio.report.pdf.scopePositions'),
            ]));
        }
        lines.push('');
    }

    if (summary.valuationHold.length) {
        lines.push(`## ${t('portfolio.report.pdf.holdsTitle')}`, '');
        for (const hold of summary.valuationHold) {
            const since = hold.effective_date ? t('portfolio.report.pdf.holdSince', { date: date(hold.effective_date) }) : '';
            lines.push(`- ${cell(hold.ticker)}: ${cell(hold.reason)}${since}`);
        }
        lines.push('');
    }

    lines.push(`## ${t('portfolio.report.pdf.riskTitle')}`, '');
    const metrics = tearsheet?.status === 'ok' ? tearsheet.metrics : null;
    if (!metrics || metrics.status !== 'ok') {
        lines.push(t('portfolio.report.pdf.riskNone'));
    } else if (metrics.n_observations < MIN_SESSIONS_FOR_RISK_METRICS) {
        lines.push(t('portfolio.report.pdf.riskFew', { count: metrics.n_observations, min: MIN_SESSIONS_FOR_RISK_METRICS }));
    } else {
        const pct = (v: number | null) => formatPercent(v, { digits: 2 }, ND, locale);
        lines.push(...header([t('portfolio.report.pdf.metric'), t('portfolio.report.pdf.value')]));
        lines.push(row([t('portfolio.report.pdf.sessions'), String(metrics.n_observations)]));
        lines.push(row([t('portfolio.report.pdf.cumulative'), pct(metrics.cumulative_return)]));
        lines.push(row([t('portfolio.report.pdf.sharpe'), formatNumber(metrics.sharpe, { maximumFractionDigits: 2 }, ND, locale)]));
        lines.push(row([t('portfolio.report.pdf.maxDrawdown'), pct(metrics.max_drawdown)]));
        lines.push(row([t('portfolio.report.pdf.winRate'), pct(metrics.win_rate)]));
    }
    lines.push('');
    return lines.join('\n');
}
