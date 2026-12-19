/** Start these ESM imports only after the chart's client effects mount. */
export const loadChartEngine = () => import('lightweight-charts');
export const loadTechnicalChart = () => {
    // Primera carga sin cascada: el motor (lightweight-charts) y el
    // componente del gráfico son chunks independientes; pedirlos en
    // serie sumaba dos viajes de red antes del primer píxel del lienzo.
    // En paralelo el motor ya está en el navegador cuando el efecto del
    // gráfico lo pide (import() reutiliza la misma promesa). Un fallo de
    // la precarga no se traga aquí: el gráfico vuelve a pedirlo y su
    // recuperación (ChartLoadRecovery) declara el error con reintento.
    void loadChartEngine().catch(() => {});
    return import('./CompanyTechnicalChart');
};
export const CHART_LOAD_LIMIT_MS = 15_000;
