'use client';

import Link from 'next/link';
import { useMemo } from 'react';
import { useT, useFormat } from '@/lib/i18n/client';
import { buildAllocationSlices } from '@/lib/portfolio-allocation';
import { duplicateHoldingSymbols } from '@/lib/portfolio-scope';
import { cashFreshness } from './PortfolioDataNotice';
import type { PortfolioSummary as PortfolioSummaryType } from '@/lib/actions/portfolio.actions';

type Attention = { id: string; text: string; href: string; action: string };

/**
 * Decisión diaria al entrar en Cartera: qué cambió (última foto diaria,
 * si es comparable), qué merece atención hoy (máx. 3, priorizado) y la
 * siguiente acción. Sin nada accionable se dice en una línea
 * («Sin acciones hoy») en vez de rellenar con ruido. Solo datos que ya
 * trae el resumen: no se inventa tiempo real ni respuesta de IA.
 * El detalle de cada aviso vive tras la (i) de la línea de frescura y
 * en Posiciones/Ajustes; aquí solo va la frase corta accionable.
 */
export default function PortfolioDailyDecision({ summary }: { summary: PortfolioSummaryType }) {
    const ti = useT();
    const f = useFormat();
    const attention = useMemo<Attention[]>(() => {
        const items: Attention[] = [];
        const duplicates = duplicateHoldingSymbols(summary.holdings);
        if (duplicates.length > 0) {
            items.push({
                id: 'duplicate',
                text: ti('portfolio.decision.duplicate', { tickers: duplicates.join(', ') }),
                href: '/portfolio?tab=movimientos',
                action: ti('portfolio.decision.review'),
            });
        }
        if ((summary.valuationHold ?? []).length > 0) {
            items.push({
                id: 'valuation-hold',
                text: ti('portfolio.decision.valuationHold', { tickers: (summary.valuationHold ?? []).map((h) => h.ticker).join(', ') }),
                href: '/portfolio?tab=posiciones',
                action: ti('portfolio.decision.positions'),
            });
        }
        if (summary.status === 'incomplete_fx') {
            items.push({
                id: 'fx',
                text: ti('portfolio.decision.fxMissing', { n: (summary.missingFx ?? []).length }),
                href: '/portfolio?tab=posiciones',
                action: ti('portfolio.decision.positions'),
            });
        }
        const known = summary.holdings.filter((holding) => !holding.valueMissing && !holding.valuationHold && (holding.quantity === undefined || holding.quantity > 0));
        const top = buildAllocationSlices(known)[0] ?? null;
        if (top && top.percentage >= 50) {
            items.push({
                id: 'concentration',
                text: ti('portfolio.decision.concentration', {
                    symbol: top.symbol,
                    pct: f.formatPercent(top.percentage, { fromRatio: false, digits: 1 }),
                }),
                href: `/research/${encodeURIComponent(top.symbol)}`,
                action: ti('portfolio.decision.review'),
            });
        }
        if (summary.holdings.some((holding) => Boolean(holding.costReviewMessage))) {
            items.push({
                id: 'cost-review',
                text: ti('portfolio.decision.costReview'),
                href: '/settings',
                action: ti('portfolio.decision.review'),
            });
        }
        if (summary.quality) {
            const { stale } = cashFreshness(summary.quality);
            if (stale) {
                items.push({
                    id: 'cash-stale',
                    text: ti('portfolio.decision.cashStale', {
                        cash: f.formatDate(stale.cashDate),
                        positions: f.formatDate(stale.positionsDate),
                    }),
                    href: '/settings',
                    action: ti('portfolio.decision.review'),
                });
            }
        }
        return items.slice(0, 3);
    }, [summary, ti, f]);

    if (summary.holdings.length === 0) return null;
    const change = summary.dailyChange ?? null;
    return (
        <section aria-label={ti('portfolio.decision.title')} data-testid="portfolio-daily-decision" className="mb-4 rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h2 className="text-sm font-semibold text-gray-100">{ti('portfolio.decision.title')}</h2>
                {change ? (
                    <p className="text-sm text-gray-400">
                        {ti('portfolio.decision.changedDaily', {
                            date: f.formatDate(change.snapshotDate),
                            pct: f.formatPercent(change.dailyReturn, { fromRatio: true, digits: 2, signDisplay: 'always' }),
                            amount: f.formatMoney(change.amountBase, change.baseCurrency, { signDisplay: 'auto' }),
                        })}
                    </p>
                ) : null}
                {attention.length === 0 ? (
                    <p className="text-sm text-gray-400">{ti('portfolio.decision.noActions')}</p>
                ) : null}
            </div>
            {attention.length > 0 ? (
                <ul className="mt-1 space-y-0.5">
                    {attention.map((item) => (
                        <li key={item.id} className="flex flex-wrap items-center gap-x-2 text-sm text-gray-300">
                            <span>{item.text}</span>
                            <Link prefetch={false} href={item.href} className="inline-flex min-h-11 items-center font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200">
                                {item.action}
                            </Link>
                        </li>
                    ))}
                </ul>
            ) : null}
        </section>
    );
}
