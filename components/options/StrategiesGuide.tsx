import { getFormat, getT } from '@/lib/i18n/server';
import {
    analyzeStrategy,
    bearPutSpread,
    bullCallSpread,
    collar,
    coveredCall,
    ironCondor,
    payoffPerShare,
    protectivePut,
    type Strategy,
} from '@/lib/options/strategies';

/**
 * Guía de estrategias básicas sobre un ejemplo hipotético declarado
 * (acción a 100 USD). Cada tarjeta enseña SIEMPRE el riesgo máximo junto al
 * nombre: nadie debería llegar al gráfico sin haber visto el tope de
 * pérdida. Educación e investigación, nunca recomendación personalizada.
 */

const SHARE_COST = 100;
const CURRENCY = 'USD';

function PayoffChart({ strategy, ariaLabel }: { strategy: Strategy; ariaLabel: string }) {
    const from = 60;
    const to = 140;
    const spots = Array.from({ length: 33 }, (_, i) => from + ((to - from) * i) / 32);
    const values = spots.map((spot) => payoffPerShare(strategy, spot));
    const maxAbs = Math.max(5, ...values.map((value) => Math.abs(value)));
    const width = 320;
    const height = 120;
    const x = (spot: number) => ((spot - from) / (to - from)) * (width - 16) + 8;
    const y = (value: number) => height / 2 - (value / maxAbs) * (height / 2 - 10);
    const points = spots.map((spot, i) => `${x(spot).toFixed(1)},${y(values[i]).toFixed(1)}`).join(' ');
    return (
        <svg role="img" aria-label={ariaLabel} viewBox={`0 0 ${width} ${height}`} className="w-full">
            <line x1="8" y1={y(0)} x2={width - 8} y2={y(0)} stroke="#6b7280" strokeWidth="1" />
            <polyline points={points} fill="none" stroke="#bef264" strokeWidth="2.5" />
            <g fill="#9ca3af" fontSize="11">
                <text x="8" y={height - 2}>{from}</text>
                <text x={x(100) - 10} y={height - 2}>100</text>
                <text x={width - 28} y={height - 2}>{to}</text>
            </g>
        </svg>
    );
}

export async function StrategiesGuide() {
    const t = await getT();
    const fmt = await getFormat();
    const money = (value: number) => fmt.formatMoney(value, CURRENCY);
    const signed = (value: number) => fmt.formatMoney(value, CURRENCY, { signDisplay: 'always' });

    const cards: Array<{
        strategy: Strategy;
        name: string;
        what: string;
        whenYes: string;
        whenNo: string;
    }> = [
        {
            strategy: coveredCall({ shareCost: SHARE_COST, strike: 110, premium: 3 }),
            name: t('investors.strategies.coveredCall.name'),
            what: t('investors.strategies.coveredCall.what', { strike: money(110), premium: money(3) }),
            whenYes: t('investors.strategies.coveredCall.whenYes', { strike: money(110) }),
            whenNo: t('investors.strategies.coveredCall.whenNo'),
        },
        {
            strategy: protectivePut({ shareCost: SHARE_COST, strike: 90, premium: 2 }),
            name: t('investors.strategies.protectivePut.name'),
            what: t('investors.strategies.protectivePut.what', { strike: money(90), premium: money(2) }),
            whenYes: t('investors.strategies.protectivePut.whenYes'),
            whenNo: t('investors.strategies.protectivePut.whenNo'),
        },
        {
            strategy: collar({ shareCost: SHARE_COST, putStrike: 90, putPremium: 2, callStrike: 115, callPremium: 1.5 }),
            name: t('investors.strategies.collar.name'),
            what: t('investors.strategies.collar.what', { putStrike: money(90), callStrike: money(115) }),
            whenYes: t('investors.strategies.collar.whenYes', { putStrike: money(90), callStrike: money(115) }),
            whenNo: t('investors.strategies.collar.whenNo'),
        },
        {
            strategy: bullCallSpread({ longStrike: 100, longPremium: 6, shortStrike: 110, shortPremium: 2 }),
            name: t('investors.strategies.bullCallSpread.name'),
            what: t('investors.strategies.bullCallSpread.what', { longStrike: money(100), shortStrike: money(110) }),
            whenYes: t('investors.strategies.bullCallSpread.whenYes'),
            whenNo: t('investors.strategies.bullCallSpread.whenNo'),
        },
        {
            strategy: bearPutSpread({ longStrike: 100, longPremium: 5, shortStrike: 90, shortPremium: 1.5 }),
            name: t('investors.strategies.bearPutSpread.name'),
            what: t('investors.strategies.bearPutSpread.what', { longStrike: money(100), shortStrike: money(90) }),
            whenYes: t('investors.strategies.bearPutSpread.whenYes', { shortStrike: money(90) }),
            whenNo: t('investors.strategies.bearPutSpread.whenNo', { shortStrike: money(90) }),
        },
        {
            strategy: ironCondor({
                longPutStrike: 85,
                longPutPremium: 0.5,
                shortPutStrike: 90,
                shortPutPremium: 1.5,
                shortCallStrike: 110,
                shortCallPremium: 1.5,
                longCallStrike: 115,
                longCallPremium: 0.5,
            }),
            name: t('investors.strategies.ironCondor.name'),
            what: t('investors.strategies.ironCondor.what', {
                shortPutStrike: money(90),
                longPutStrike: money(85),
                shortCallStrike: money(110),
                longCallStrike: money(115),
            }),
            whenYes: t('investors.strategies.ironCondor.whenYes'),
            whenNo: t('investors.strategies.ironCondor.whenNo'),
        },
    ];

    return (
        <section aria-label={t('investors.strategies.title')} className="flex flex-col gap-4">
            <h2 className="text-lg font-medium text-gray-100">{t('investors.strategies.title')}</h2>
            <p className="text-sm leading-6 text-gray-400">
                {t('investors.strategies.intro', { share: money(SHARE_COST) })}
            </p>
            <div className="flex flex-col gap-3 rounded-2xl border border-gray-800 bg-surface-1 p-5">
                <h3 className="text-base font-medium text-gray-100">{t('investors.strategies.premiumTitle')}</h3>
                <p className="text-sm leading-6 text-gray-300">
                    {t('investors.strategies.premiumBody', { premium: money(2), total: money(200) })}
                </p>
                <h3 className="text-base font-medium text-gray-100">{t('investors.strategies.assignmentTitle')}</h3>
                <p className="text-sm leading-6 text-gray-300">{t('investors.strategies.assignmentBody')}</p>
                <p className="text-sm leading-6 text-amber-200">{t('investors.strategies.notAdvice')}</p>
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {cards.map((card) => {
                    const analysis = analyzeStrategy(card.strategy);
                    const maxRisk =
                        analysis.maxLossPerShare === 'unlimited'
                            ? t('investors.strategies.unlimited')
                            : `${money(analysis.maxLossPerShare)} ${t('investors.strategies.perShare')} · ${money(analysis.maxLossPerShare * 100)} ${t('investors.strategies.perContract')}`;
                    const maxGain =
                        analysis.maxGainPerShare === 'unlimited'
                            ? t('investors.strategies.unlimited')
                            : `${signed(analysis.maxGainPerShare)} ${t('investors.strategies.perShare')}`;
                    return (
                        <article
                            key={card.strategy.id}
                            className="flex min-w-0 flex-col gap-3 rounded-2xl border border-gray-800 bg-surface-1 p-5"
                        >
                            <h3 className="text-base font-medium text-gray-100">{card.name}</h3>
                            <p className="rounded-xl border border-red-900/60 bg-red-950/30 px-3 py-2 text-sm text-red-200">
                                <strong>{t('investors.strategies.maxRisk')}:</strong> {maxRisk}
                            </p>
                            <p className="text-sm leading-6 text-gray-300">{card.what}</p>
                            <PayoffChart
                                strategy={card.strategy}
                                ariaLabel={t('investors.strategies.chartAria', { name: card.name })}
                            />
                            <dl className="grid grid-cols-1 gap-1 text-sm text-gray-300">
                                <div className="flex flex-wrap gap-x-2">
                                    <dt className="text-gray-500">{t('investors.strategies.maxGain')}:</dt>
                                    <dd>{maxGain}</dd>
                                </div>
                                <div className="flex flex-wrap gap-x-2">
                                    <dt className="text-gray-500">{t('investors.strategies.breakeven')}:</dt>
                                    <dd>{analysis.breakevens.map((spot) => money(spot)).join(' · ')}</dd>
                                </div>
                            </dl>
                            <p className="text-sm leading-6 text-gray-300">
                                <strong className="text-gray-100">{t('investors.strategies.whenYes')}.</strong> {card.whenYes}
                            </p>
                            <p className="text-sm leading-6 text-gray-300">
                                <strong className="text-gray-100">{t('investors.strategies.whenNo')}.</strong> {card.whenNo}
                            </p>
                        </article>
                    );
                })}
            </div>
        </section>
    );
}
