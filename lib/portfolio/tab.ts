export const PORTFOLIO_TABS = [
  'resumen',
  'historial',
  'prevision',
  'dividendos',
  'posiciones',
  'movimientos',
  'factores',
  'patrimonio',
] as const;

export type PortfolioTab = (typeof PORTFOLIO_TABS)[number];

const TAB_ALIASES: Record<string, PortfolioTab> = { estrategia: 'factores' };

export function normalizePortfolioTab(value: string | null | undefined): PortfolioTab {
  if (value && Object.hasOwn(TAB_ALIASES, value)) return TAB_ALIASES[value];
  return (PORTFOLIO_TABS as readonly string[]).includes(value ?? '') ? (value as PortfolioTab) : 'resumen';
}

export function isAllowedPortfolioTabParam(value: string | null | undefined): value is string {
  if (!value) return false;
  return Object.hasOwn(TAB_ALIASES, value) || (PORTFOLIO_TABS as readonly string[]).includes(value);
}
