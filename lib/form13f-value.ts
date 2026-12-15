/**
 * El campo <value> del 13F se guarda tal cual (sin convertir). Hasta el
 * esquema EDGAR vigente el 03/01/2023 la SEC lo pedía en MILES de dólares;
 * desde esa fecha va en DÓLARES enteros (misma regla que el dataset 13F del
 * backend, form13f_dataset.py: manda la fecha de presentación, no el
 * periodo). Sin fecha de presentación se aproxima por el periodo: los
 * informes del 31/12/2022 se presentaron ya en dólares.
 * Fuente: SEC, Form 13F XML technical specification (EDGAR).
 */
const DOLLARS_FILED_FROM = '2023-01-03';
const DOLLARS_REPORT_FROM = '2022-12-31';

export function form13fValueToUsd(
    raw: number | null | undefined,
    reportDate: string | null | undefined,
    filedDate?: string | null | undefined,
): number | null {
    if (raw === null || raw === undefined || !Number.isFinite(raw)) return null;
    if (filedDate) return filedDate >= DOLLARS_FILED_FROM ? raw : raw * 1000;
    if (!reportDate) return null;
    return reportDate >= DOLLARS_REPORT_FROM ? raw : raw * 1000;
}
