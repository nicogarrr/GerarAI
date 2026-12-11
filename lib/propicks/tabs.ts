const PROPICKS_TABS = ['picks', 'oportunidades', 'joyas', 'deepvalue', 'radar', 'backtest', 'paper', 'estrategia'] as const;

export type ProPicksTab = (typeof PROPICKS_TABS)[number];

export function isProPicksTab(value: unknown): value is ProPicksTab {
    return PROPICKS_TABS.some((tab) => tab === value);
}
