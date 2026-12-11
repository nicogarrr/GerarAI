/** Start these ESM imports only after the chart's client effects mount. */
export const loadTechnicalChart = () => import('./CompanyTechnicalChart');
export const loadChartEngine = () => import('lightweight-charts');
export const CHART_LOAD_LIMIT_MS = 15_000;
