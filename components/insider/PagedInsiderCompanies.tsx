'use client';

import { useState } from 'react';
import { useT } from '@/lib/i18n/client';
import { Pager } from '@/components/research/Pager';
import { CompanyCard } from '@/components/insider/InsiderOperationsView';
import type { InsiderOperationsCompany, InsiderOperationsInsider, InsiderOperationsSide } from '@/lib/actions/insider.actions';
import { insiderName } from '@/lib/insider/format';

const PAGE_SIZE = 10;

function mergeSide(a: InsiderOperationsSide, b: InsiderOperationsSide): InsiderOperationsSide {
    const trades = a.trades + b.trades;
    const shares = a.shares + b.shares;
    const value = a.value + b.value;
    const rowsWithoutValue = a.rows_without_value + b.rows_without_value;
    const rowsWithoutShares = (a.rows_without_shares ?? 0) + (b.rows_without_shares ?? 0);
    // Precio medio solo si es completo en ambas mitades (misma regla que el
    // motor): con filas sin importe/acciones un medio parcial pareceria total.
    const complete = trades > 0 && rowsWithoutValue === 0 && rowsWithoutShares === 0 && a.avg_price !== null && b.avg_price !== null;
    return {
        trades,
        shares,
        value,
        avg_price: complete && shares > 0 ? value / shares : null,
        shares_without_value: a.shares_without_value + b.shares_without_value,
        rows_without_value: rowsWithoutValue,
        rows_without_shares: rowsWithoutShares,
    };
}

/** Identidad VISIBLE del insider (misma regla que el feed): nombre sin
 *  acentos/mayúsculas y cargo visible (officer_title o role, no ambos:
 *  exigir los dos dejaba a la misma persona en dos filas). */
const visibleInsiderKey = (row: InsiderOperationsInsider): string => {
    const name = insiderName(row.insider)
        .normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
    const role = (row.officer_title || row.role || '').trim().toLowerCase();
    return `${name}|${role}`;
};

/** Filas de insider sin duplicados: la fila exacta repetida es el mismo
 *  dato dos veces (se descarta, no se suma); filas distintas de la misma
 *  persona visible se fusionan sumando. Vale también para una empresa que
 *  llega una sola vez: antes sus insiders no se deduplicaban nunca. */
function dedupeInsiders(rows: InsiderOperationsInsider[], dropExact = true): InsiderOperationsInsider[] {
    const seenExact = new Set<string>();
    const byKey = new Map<string, InsiderOperationsInsider>();
    for (const row of rows) {
        const exact = JSON.stringify(row);
        if (dropExact && seenExact.has(exact)) continue;
        seenExact.add(exact);
        const key = visibleInsiderKey(row);
        const prev = byKey.get(key);
        if (!prev) { byKey.set(key, row); continue; }
        byKey.set(key, {
            ...prev,
            buy: mergeSide(prev.buy, row.buy),
            sell: mergeSide(prev.sell, row.sell),
            last_tx: [prev.last_tx, row.last_tx].filter(Boolean).sort().at(-1) ?? null,
        });
    }
    return [...byKey.values()];
}

function mergeInsiders(a: InsiderOperationsInsider[], b: InsiderOperationsInsider[]): InsiderOperationsInsider[] {
    return dedupeInsiders([...a, ...b], false);
}

/** Duplicado exacto: mismos filings, periodo, totales e insiders (REPX
 *  llegando igual por cartera y por watchlist). Sumarlo duplicaria cada
 *  importe; solo se fusiona sumando cuando las mitades difieren. */
function sameCompanyData(a: InsiderOperationsCompany, b: InsiderOperationsCompany): boolean {
    return a.filings === b.filings
        && a.amended_filings === b.amended_filings
        && a.excluded_codes === b.excluded_codes
        && a.excluded_derivative === b.excluded_derivative
        && a.rows_without_date === b.rows_without_date
        && JSON.stringify(a.period) === JSON.stringify(b.period)
        && JSON.stringify(a.totals) === JSON.stringify(b.totals)
        // Sin orden: el mismo agregado con los insiders en otro orden es el
        // mismo duplicado; compararlo tal cual lo sumaba dos veces.
        && JSON.stringify([...a.insiders].map((r) => JSON.stringify(r)).sort())
            === JSON.stringify([...b.insiders].map((r) => JSON.stringify(r)).sort());
}

/** Una tarjeta por ticker: el mismo emisor puede llegar dos veces (cartera y
 *  watchlist, p. ej. REPX duplicado en produccion). Se fusionan totales e
 *  insiders en vez de pintar la empresa repetida; la cartera gana el origen.
 *  El duplicado exacto no se suma: es el mismo dato dos veces. */
export function dedupeInsiderCompanies(companies: InsiderOperationsCompany[]): InsiderOperationsCompany[] {
    const byTicker = new Map<string, InsiderOperationsCompany>();
    for (const rawCompany of companies) {
        // Normalizar antes de comparar: si no, un duplicado exacto con una
        // fila de insider repetida no casaba con la mitad ya deduplicada.
        const company = { ...rawCompany, insiders: dedupeInsiders(rawCompany.insiders) };
        const key = company.ticker.trim().toUpperCase();
        const prev = byTicker.get(key);
        if (!prev) { byTicker.set(key, { ...company, ticker: key }); continue; }
        if (sameCompanyData(prev, company)) {
            byTicker.set(key, {
                ...prev,
                origin: prev.origin === 'cartera' || company.origin === 'cartera' ? 'cartera' : 'watchlist',
            });
            continue;
        }
        const from = [prev.period.from, company.period.from].filter(Boolean).sort()[0] ?? null;
        const to = [prev.period.to, company.period.to].filter(Boolean).sort().at(-1) ?? null;
        byTicker.set(key, {
            ...prev,
            origin: prev.origin === 'cartera' || company.origin === 'cartera' ? 'cartera' : 'watchlist',
            period: { from, to },
            filings: prev.filings + company.filings,
            amended_filings: prev.amended_filings + company.amended_filings,
            totals: { buy: mergeSide(prev.totals.buy, company.totals.buy), sell: mergeSide(prev.totals.sell, company.totals.sell) },
            insiders: mergeInsiders(prev.insiders, company.insiders),
            excluded_codes: prev.excluded_codes + company.excluded_codes,
            excluded_derivative: prev.excluded_derivative + company.excluded_derivative,
            rows_without_date: prev.rows_without_date + company.rows_without_date,
        });
    }
    return [...byTicker.values()];
}

/** Lista paginada de empresas con operaciones insider: sin páginas, cartera +
 *  watchlist pintaban cientos de tarjetas seguidas y el scroll móvil era
 *  interminable (regla de Nico: paginador arriba y abajo, 2026-10-07). */
export function PagedInsiderCompanies({ companies: rawCompanies }: { companies: InsiderOperationsCompany[] }) {
    const t = useT();
    const companies = dedupeInsiderCompanies(rawCompanies);
    const [page, setPage] = useState(1);
    const pages = Math.max(1, Math.ceil(companies.length / PAGE_SIZE));
    const currentPage = Math.min(page, pages);
    const visible = companies.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);
    const pager = pages > 1 ? (
        <Pager label={t('insider.operations.pagerUnit')} onPage={setPage} page={currentPage} pages={pages} total={companies.length} />
    ) : null;
    return (
        <>
            {pager}
            {visible.map((company) => <CompanyCard key={company.ticker} company={company} />)}
            {pager}
        </>
    );
}
