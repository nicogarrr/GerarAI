'use client';

import Link from 'next/link';
import { useMemo } from 'react';
import { useT, useFormat } from '@/lib/i18n/client';
import { duplicateHoldingSymbols } from '@/lib/portfolio-scope';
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
export default function PortfolioDailyDecision({ summary, className = '' }: { summary: PortfolioSummaryType; className?: string }) {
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
        // La concentración NO se repite aquí: justo encima, la alerta de
        // PortfolioAtAGlance ya la declara desde el 25 % con las dos
        // bases (posiciones y patrimonio neto), el impacto de un -20 %
        // y enlace a Riesgo. Repetirla en «Hoy» desde el 50 % era la
        // misma métrica dos veces en la primera pantalla de Resumen.
        if (summary.holdings.some((holding) => Boolean(holding.costReviewMessage))) {
            items.push({
                id: 'cost-review',
                text: ti('portfolio.decision.costReview'),
                href: '/settings',
                action: ti('portfolio.decision.review'),
            });
        }
        // La caja desfasada NO se repite aquí: sus fechas ya van junto al
        // total (PortfolioAtAGlance) y el detalle con días de desfase tras
        // la (i) de frescura (PortfolioDataNotice). Repetirla en «Hoy»
        // era la tercera copia del mismo aviso en Resumen.
        return items.slice(0, 3);
    }, [summary, ti]);

    if (summary.holdings.length === 0) return null;
    const change = summary.dailyChange ?? null;
    // «Hoy» solo si la foto es de hoy: con el cierre de ayer (o de hace
    // días) el título y el «sin acciones» no pueden fecharse hoy; la
    // línea ya declara la fecha de la foto.
    const staleSnapshot = change !== null && !change.isToday;
    return (
        <section aria-label={ti(staleSnapshot ? 'portfolio.decision.titleStale' : 'portfolio.decision.title')} data-testid="portfolio-daily-decision" className={`mb-4 rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-3 ${className}`}>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h2 className="text-sm font-semibold text-gray-100">{ti(staleSnapshot ? 'portfolio.decision.titleStale' : 'portfolio.decision.title')}</h2>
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
                    <p className="text-sm text-gray-400">{ti(staleSnapshot ? 'portfolio.decision.noActionsStale' : 'portfolio.decision.noActions')}</p>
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
