'use client';

import type { PortfolioDataQuality } from '@/lib/actions/portfolio.actions';
import { useT, useFormat } from '@/lib/i18n/client';

/** A partir de aquí la caja se considera desfasada respecto a las
 *  posiciones y se avisa: con menos de una semana es el desfase habitual
 *  de la sincronización del bróker y las fechas del detalle bastan. */
export const CASH_STALE_THRESHOLD_DAYS = 7;

/**
 * Días que la caja va por detrás de las posiciones (A11, vivo 11-dic:
 * posiciones a 11 dic 2026 y caja a 27 nov 2026, 14 días, sin ningún aviso
 * visible: el neto mezclaba ambas fechas en silencio). null = sin desfase
 * que avisar (sin fechas, caja al día o por debajo del umbral).
 */
export function cashStaleLagDays(quality: PortfolioDataQuality): { days: number; positionsDate: string; cashDate: string } | null {
    const latest = (dates: readonly string[]): string | null => {
        const valid = dates.filter((d) => /^\d{4}-\d{2}-\d{2}$/.test(d)).sort();
        return valid.length ? valid[valid.length - 1] : null;
    };
    const positions = latest(quality.position_dates);
    const cash = latest(quality.cash_dates);
    if (!positions || !cash) return null;
    const days = Math.round((Date.parse(`${positions}T00:00:00Z`) - Date.parse(`${cash}T00:00:00Z`)) / 86_400_000);
    if (days < CASH_STALE_THRESHOLD_DAYS) return null;
    return { days, positionsDate: positions, cashDate: cash };
}

/**
 * Aviso de calidad de datos de la cartera.
 *
 * `mode` separa las dos mitades: los avisos (coste pendiente de revisión,
 * captura sin conciliar) viven en la primera pantalla (Resumen) y el
 * detalle administrativo (fechas, caja, «valoraciones guardadas») vive en
 * la pestaña Historial. Por defecto se pintan las dos, como antes.
 */
export default function PortfolioDataNotice({ quality, mode = 'full' }: { quality?: PortfolioDataQuality | null; mode?: 'full' | 'warnings' | 'details' }) {
    const ti = useT();
    const f = useFormat();
    if (!quality || quality.status === 'no_portfolio') return null;
    const stale = cashStaleLagDays(quality);
    const hasWarnings = stale !== null || quality.missing_cost_positions > 0 || quality.position_sources.includes('screenshot_confirmed');
    if (mode === 'warnings' && !hasWarnings) return null;
    const staleWarning = stale ? (
        <p className="mt-2 text-amber-300">
            {ti('portfolio.dataNotice.cashStaleWarning', {
                days: stale.days,
                positions: f.formatDate(stale.positionsDate),
                cash: f.formatDate(stale.cashDate),
            })}
        </p>
    ) : null;
    const warnings = (
        <>
            {staleWarning}
            {quality.missing_cost_positions > 0 && <p className="mt-2 text-amber-300">
                {ti('portfolio.dataNotice.missingCostPrefix', { count: quality.missing_cost_positions === 1 ? ti('portfolio.dataNotice.positionOne') : ti('portfolio.dataNotice.positionMany', { n: quality.missing_cost_positions }) })}
                {quality.position_sources.includes('ibkr_flex') ? ti('portfolio.dataNotice.missingCostIbkr') : ti('portfolio.dataNotice.missingCostManual')}
                {ti('portfolio.dataNotice.missingCostSuffix')}
            </p>}
            {quality.position_sources.includes('screenshot_confirmed') && <p className="mt-2 text-amber-300">
                {ti('portfolio.dataNotice.screenshotLine1')}
                {ti('portfolio.dataNotice.screenshotLine2')}
                {ti('portfolio.dataNotice.screenshotLine3')}
            </p>}
        </>
    );
    const details = (
        <details className="mt-2">
            <summary className="min-h-11 cursor-pointer py-2 sm:min-h-10">{ti('portfolio.dataNotice.detailsSummary')}</summary>
            <p className="mt-2">{ti('portfolio.dataNotice.datesLine', {
                    positionDates: quality.position_dates.map((d) => f.formatDate(d)).join(', ') || ti('portfolio.dataNotice.dateUnavailable'),
                    cashDates: quality.cash_dates.map((d) => f.formatDate(d)).join(', ') || ti('portfolio.dataNotice.dateUnavailable'),
                })}</p>
            {/* En modo detalle las fechas ya se ven arriba: el aviso va junto
                a ellas. En modo completo el aviso ya está en `warnings`, así
                que aquí solo se pinta en modo detalle para no duplicarlo. */}
            {mode === 'details' ? staleWarning : null}
            <p className="mt-2">{ti('portfolio.dataNotice.cashLine', {
                    balances: Object.entries(quality.cash_native).map(([currency, balance]) => f.formatMoney(balance, currency)).join(' · ') || ti('portfolio.dataNotice.noBalances'),
                })}</p>
            <p className="mt-2">{ti('portfolio.dataNotice.snapshotsLine', { snapshots: quality.snapshots, complete: quality.complete_snapshots, returns: quality.return_observations })}</p>
        </details>
    );
    if (mode === 'details') {
        return (
            <div className="mb-4 rounded-lg border border-gray-700 bg-gray-900/40 p-3 text-sm text-gray-400" role="note">
                {details}
            </div>
        );
    }
    return (
        <div className="mb-4 rounded-lg border border-gray-700 bg-gray-900/40 p-3 text-sm text-gray-400" role="note">
            {warnings}
            {mode === 'full' ? details : null}
        </div>
    );
}
