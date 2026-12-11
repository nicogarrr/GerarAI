/**
 * Catálogo canónico de 20 métricas del screener: las que el motor calcula
 * (están en el catálogo de lib/screener-metrics.ts y el backend las lista en
 * metric-coverage cuando alguna empresa tiene dato). No es un ranking de
 * «más usadas»: no hay telemetría de uso. Solo se muestran las que la
 * cobertura medida en vivo confirma; sin cobertura no se afirma ninguna.
 */
export const SCREENER_CATALOG_KEYS = [
    'roic', 'roe', 'roa', 'roce',
    'gross_margin', 'operating_margin', 'net_margin', 'fcf_margin', 'fcf_conversion',
    'revenue_growth',
    'net_debt_to_ebitda', 'debt_to_equity',
    'dividend_yield_ttm', 'margen_seguridad',
    'market_cap', 'revenue', 'net_income', 'free_cash_flow', 'ebitda',
    'quality_moat_score',
] as const;

export function visibleCatalogKeys(coverage: readonly string[] | null | undefined): string[] {
    if (!coverage) return [];
    const have = new Set(coverage);
    return SCREENER_CATALOG_KEYS.filter((key) => have.has(key));
}

/** Enlace que abre el formulario con la métrica ya elegida (sin ejecutar). */
export function screenerCatalogHref(key: string): string {
    return `/screener?tab=filtros&${new URLSearchParams({ left: key, operator: '>=' }).toString()}`;
}
