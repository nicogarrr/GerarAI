import type { TranslateFn } from '../i18n/translate';

const COMPONENT_LABEL_KEYS = {
    'IEAG.AS': 'portfolio.benchmarkComponentLabels.euroAggregate',
    'AGGH.AS': 'portfolio.benchmarkComponentLabels.globalEurHedged',
    'AGG': 'portfolio.benchmarkComponentLabels.usAggregate',
    'TLT': 'portfolio.benchmarkComponentLabels.treasuryLong',
    'IEF': 'portfolio.benchmarkComponentLabels.treasuryIntermediate',
    'LQD': 'portfolio.benchmarkComponentLabels.investmentGrade',
    'HYG': 'portfolio.benchmarkComponentLabels.highYield',
    'TIP': 'portfolio.benchmarkComponentLabels.inflationLinked',
    'EMB': 'portfolio.benchmarkComponentLabels.emergingDollar',
    'BIL': 'portfolio.benchmarkComponentLabels.treasuryBills',
    'GLD': 'portfolio.benchmarkComponentLabels.gold',
    'DBC': 'portfolio.benchmarkComponentLabels.commodities',
    'VNQ': 'portfolio.benchmarkComponentLabels.usRealEstate',
} as const;

/** Localize known descriptive labels; retain provider-supplied names for unknown symbols. */
export function benchmarkComponentLabel(symbol: string, fallback: string, t: TranslateFn): string {
    if (!Object.hasOwn(COMPONENT_LABEL_KEYS, symbol)) return fallback;
    return t(COMPONENT_LABEL_KEYS[symbol as keyof typeof COMPONENT_LABEL_KEYS]);
}
