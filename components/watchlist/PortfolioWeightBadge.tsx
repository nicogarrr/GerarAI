import { cache } from 'react';
import { getPortfolioSummary } from '@/lib/actions/portfolio.actions';
import { allocationWeightBySymbol, valuedOpenHoldings } from '@/lib/portfolio-allocation';
import { getFormat, getT } from '@/lib/i18n/server';
import { Badge } from '@/components/ui/badge';

/**
 * Peso en cartera de una fila de seguimiento, con la MISMA lectura y la
 * misma regla de reparto que la página de Cartera (getPortfolioSummary +
 * buildAllocationSlices sobre posiciones con valor conocido): una cartera,
 * una cifra. La lectura se deduplica por petición con cache() y la página
 * la monta en su propio Suspense, así que no frena el documento.
 *
 * Sin posición, sin peso calculable o con la lectura caída no se pinta
 * nada: la ausencia de badge nunca afirma «no la tienes en cartera».
 */
const portfolioWeights = cache(async (userId: string) => {
    const summary = await getPortfolioSummary(userId);
    const known = valuedOpenHoldings(summary.holdings);
    const weights = new Map<string, { weightPercent: number; asOf: string | null }>();
    // Peso por símbolo SUMANDO sus filas, como la ficha: guardar solo la
    // última fila pintaba 10 % donde la ficha sumaba 40 %.
    for (const [symbol, weightPercent] of allocationWeightBySymbol(summary.holdings)) {
        const holding = known.find((item) => item.symbol.trim().toUpperCase() === symbol);
        weights.set(symbol, {
            weightPercent,
            asOf: holding?.asOf ?? summary.positionsAsOf ?? null,
        });
    }
    return weights;
});

export default async function PortfolioWeightBadge({ userId, symbol }: { userId: string; symbol: string }) {
    let weight: { weightPercent: number; asOf: string | null } | undefined;
    try {
        weight = (await portfolioWeights(userId)).get(symbol.trim().toUpperCase());
    } catch {
        return null;
    }
    if (!weight || !Number.isFinite(weight.weightPercent) || weight.weightPercent === 0) return null;
    const [t, { formatMarketDate, formatPercent }] = await Promise.all([getT(), getFormat()]);
    const asOf = weight.asOf
        ? t('watchlist.page.overview.portfolioWeightAsOf', { date: formatMarketDate(weight.asOf) })
        : '';
    return (
        <Badge
            variant="outline"
            className="ml-1 border-teal-800/60 px-2.5 py-1 text-sm font-normal text-teal-300/90"
            title={t('watchlist.page.overview.portfolioWeightTitle', { asOf })}
            data-testid="watchlist-portfolio-weight"
        >
            {t('watchlist.page.overview.portfolioWeight', {
                pct: formatPercent(weight.weightPercent, { fromRatio: false, digits: 1 }),
            })}
        </Badge>
    );
}
