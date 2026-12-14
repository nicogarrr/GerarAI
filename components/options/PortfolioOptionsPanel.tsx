import Link from 'next/link';

import { getPortfolioSummary, type PortfolioHolding } from '@/lib/actions/portfolio.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { isValidCurrencyCode } from '@/lib/format';
import { getFormat, getT } from '@/lib/i18n/server';
import { holdingOptionScenarios, RECORDED_EXAMPLE_HOLDING } from '@/lib/options/strategies';
import { buildAllocationSlices } from '@/lib/portfolio-allocation';
import { AuthenticationError } from '@/lib/types/errors';

/**
 * «Qué significaría sobre tu posición»: put protectora y covered call
 * aplicadas a una posición real de la cartera registrada (misma lectura que
 * Cartera, con procedencia de cada cifra) o, si no hay posición o dato
 * fiable, al ejemplo grabado declarado. Strikes y primas son hipotéticos y
 * se declaran como tales: sin cadena fiable no se inventa una cotización.
 * Educación e investigación; nunca una recomendación personalizada.
 */

type PanelPosition = {
    symbol: string;
    quantity: number;
    avgPrice: number;
    currentPrice: number;
    currency: string;
    weightPercent: number | null;
    asOf: string | null;
    isExample: boolean;
};

/** Dato fiable para calcular: sin precio actual, sin coste verificado o con valoración suspendida no se calcula sobre lo tuyo. */
function isReliable(holding: PortfolioHolding): boolean {
    return (
        holding.quantity > 0 &&
        holding.avgPrice !== null &&
        holding.avgPrice > 0 &&
        holding.currentPrice !== null &&
        holding.currentPrice > 0 &&
        !holding.valuationHold &&
        !holding.costReviewMessage &&
        !holding.quoteMissing &&
        isValidCurrencyCode(holding.nativeCurrency)
    );
}

export async function PortfolioOptionsPanel({ selectedSymbol }: { selectedSymbol?: string }) {
    const t = await getT();
    const fmt = await getFormat();

    let position: PanelPosition | null = null;
    let exampleReason = t('investors.portfolioOptions.reasonNoPosition');
    let reliableSymbols: string[] = [];
    try {
        const user = await requireAuthenticatedUser();
        const summary = await getPortfolioSummary(user.id);
        const reliable = summary.holdings.filter(isReliable);
        reliableSymbols = reliable.slice(0, 8).map((holding) => holding.symbol);
        const wanted = selectedSymbol?.trim().toUpperCase();
        const holding = reliable.find((item) => item.symbol.toUpperCase() === wanted) ?? reliable[0];
        if (holding && holding.currentPrice !== null && holding.avgPrice !== null) {
            // Misma regla de peso que Cartera/ficha: solo posiciones con valor conocido.
            const known = summary.holdings.filter((item) => !item.valueMissing && !item.valuationHold);
            const slice = known.includes(holding)
                ? buildAllocationSlices(known).find((item) => item.symbol === holding.symbol)
                : undefined;
            position = {
                symbol: holding.symbol,
                quantity: holding.quantity,
                avgPrice: holding.avgPrice,
                currentPrice: holding.currentPrice,
                currency: holding.nativeCurrency,
                weightPercent: slice?.percentage ?? null,
                asOf: holding.asOf ?? summary.positionsAsOf ?? null,
                isExample: false,
            };
        }
    } catch (error) {
        exampleReason =
            error instanceof AuthenticationError
                ? t('investors.portfolioOptions.reasonSignedOut')
                : t('investors.portfolioOptions.reasonError');
    }
    if (!position) {
        position = { ...RECORDED_EXAMPLE_HOLDING, weightPercent: null, asOf: null, isExample: true };
    }

    const scenarios = holdingOptionScenarios(position);
    const money = (value: number) => fmt.formatMoney(value, position.currency);
    const signed = (value: number) => fmt.formatMoney(value, position.currency, { signDisplay: 'always' });

    return (
        <section
            aria-label={t('investors.portfolioOptions.title')}
            className="flex flex-col gap-4 rounded-2xl border border-gray-800 bg-surface-1 p-5"
        >
            <h2 className="text-lg font-medium text-gray-100">{t('investors.portfolioOptions.title')}</h2>
            <p className="text-sm leading-6 text-gray-400">
                {t('investors.portfolioOptions.intro', { terms: t('investors.portfolioOptions.terms') })}
            </p>
            {position.isExample ? (
                <p role="status" className="rounded-xl border border-amber-900/60 bg-amber-950/30 px-3 py-2 text-sm text-amber-200">
                    {t('investors.portfolioOptions.exampleBanner', { reason: exampleReason })}
                </p>
            ) : null}
            <h3 className="text-base font-medium text-gray-100">
                {position.isExample
                    ? t('investors.portfolioOptions.examplePosition', { symbol: position.symbol })
                    : t('investors.portfolioOptions.yourPosition', { symbol: position.symbol })}
            </h3>
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-4">
                <div>
                    <dt className="text-gray-500">{t('investors.portfolioOptions.shares')}</dt>
                    <dd className="font-semibold text-gray-100">
                        {fmt.formatNumber(position.quantity, { maximumFractionDigits: 6 })}
                    </dd>
                </div>
                <div>
                    <dt className="text-gray-500">{t('investors.portfolioOptions.avgPrice')}</dt>
                    <dd className="font-semibold text-gray-100">{fmt.formatPrice(position.avgPrice, position.currency)}</dd>
                </div>
                <div>
                    <dt className="text-gray-500">{t('investors.portfolioOptions.currentPrice')}</dt>
                    <dd className="font-semibold text-gray-100">{fmt.formatPrice(position.currentPrice, position.currency)}</dd>
                </div>
                {position.weightPercent !== null ? (
                    <div>
                        <dt className="text-gray-500">{t('investors.portfolioOptions.weight')}</dt>
                        <dd className="font-semibold text-gray-100">
                            {fmt.formatPercent(position.weightPercent, { fromRatio: false })}
                        </dd>
                    </div>
                ) : null}
            </dl>
            {position.asOf ? (
                <p className="text-xs text-gray-500">
                    {t('investors.portfolioOptions.asOf', { date: fmt.formatDate(position.asOf) })}
                </p>
            ) : null}
            <p className="text-xs leading-5 text-gray-500">
                {position.isExample
                    ? t('investors.portfolioOptions.provenanceExample')
                    : t('investors.portfolioOptions.provenanceReal')}
            </p>
            {reliableSymbols.length > 1 ? (
                <nav aria-label={t('investors.portfolioOptions.choosePosition')} className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="text-gray-500">{t('investors.portfolioOptions.choosePosition')}</span>
                    {reliableSymbols.map((symbol) => (
                        <Link
                            key={symbol}
                            href={`/inversores/conceptos/opciones?posicion=${encodeURIComponent(symbol)}`}
                            aria-current={symbol === position.symbol ? 'true' : undefined}
                            className={`inline-flex min-h-11 items-center rounded-full border px-3 ${
                                symbol === position.symbol
                                    ? 'border-teal-500 text-teal-200'
                                    : 'border-gray-700 text-gray-300 hover:text-teal-200'
                            }`}
                        >
                            {symbol}
                        </Link>
                    ))}
                </nav>
            ) : null}
            <p className="text-sm leading-6 text-gray-300">
                {t('investors.portfolioOptions.contractsLine', {
                    contracts: fmt.formatNumber(scenarios.contracts),
                    covered: fmt.formatNumber(scenarios.coveredShares),
                    quantity: fmt.formatNumber(position.quantity, { maximumFractionDigits: 6 }),
                    uncovered: fmt.formatNumber(scenarios.uncoveredShares, { maximumFractionDigits: 6 }),
                })}
            </p>
            <p className="text-sm leading-6 text-gray-300">
                {t('investors.portfolioOptions.putLine', {
                    strike: money(scenarios.put.strike),
                    premium: money(scenarios.put.premiumPerShare),
                    total: money(scenarios.put.totalPremium),
                    floor: signed(scenarios.putFloorPnl),
                })}
            </p>
            <p className="text-sm leading-6 text-gray-300">
                {t('investors.portfolioOptions.callLine', {
                    strike: money(scenarios.call.strike),
                    premium: money(scenarios.call.premiumPerShare),
                    total: money(scenarios.call.totalPremium),
                    cap: signed(scenarios.callCapPnl),
                })}
            </p>
            <div className="scroll-affordance-x overflow-x-auto" role="region" aria-label={t('investors.portfolioOptions.tableCaption')} tabIndex={0}>
                <table className="w-full min-w-[34rem] text-left text-sm">
                    <caption className="pb-2 text-left text-xs text-gray-500">
                        {t('investors.portfolioOptions.tableCaption')}
                    </caption>
                    <thead>
                        <tr className="border-b border-gray-800 text-gray-500">
                            <th scope="col" className="py-2 pr-3 font-medium">{t('investors.portfolioOptions.colExpiry')}</th>
                            <th scope="col" className="py-2 pr-3 font-medium">{t('investors.portfolioOptions.colStock')}</th>
                            <th scope="col" className="py-2 pr-3 font-medium">{t('investors.portfolioOptions.colPut')}</th>
                            <th scope="col" className="py-2 font-medium">{t('investors.portfolioOptions.colCall')}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {scenarios.rows.map((row) => (
                            <tr key={row.movePercent} className="border-b border-gray-900 text-gray-200">
                                <th scope="row" className="py-2 pr-3 font-medium">
                                    {money(row.expiryPrice)} ({fmt.formatPercent(row.movePercent, { fromRatio: false, signDisplay: 'always' })})
                                </th>
                                <td className="py-2 pr-3">{signed(row.stockOnlyPnl)}</td>
                                <td className="py-2 pr-3">{signed(row.withPutPnl)}</td>
                                <td className="py-2">{signed(row.withCallPnl)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            <p className="text-sm leading-6 text-amber-200">{t('investors.portfolioOptions.warnings')}</p>
        </section>
    );
}
