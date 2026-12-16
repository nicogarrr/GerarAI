/**
 * Ámbito visible de la cartera (discrepancia A23, 12-dic-2026): dos
 * recorridos con sesión vieron la misma Cartera con neto 5.722,77 € y
 * 40.884,52 € y la misma distribución (ASTS 58,6 %). En código no hay
 * selector de cuenta ni de cartera: el total suma TODAS las filas de
 * posiciones y caja del tenant (todas sus carteras), y no existe
 * restricción única (tenant, cartera, empresa) en `positions`, así que
 * filas duplicadas de la misma empresa se suman en silencio y escalan el
 * total conservando la distribución. La pantalla no decía ni el ámbito ni
 * cuántas filas sumaba, así que dos ámbitos/estados distintos parecían una
 * divergencia de una sola cifra.
 *
 * Este helper detecta los símbolos con más de una fila para que la UI lo
 * declare junto al total en vez de publicarlo como si fuera una sola
 * posición por empresa.
 */
// @ts-expect-error TS5097: strip-types guards require an explicit extension.
import { createTranslator } from './i18n/translate.ts';

export type PortfolioScopeDeclaration = {
    positions?: unknown;
    cash?: unknown;
    portfolio_id?: unknown;
    canonical_scope_decided?: unknown;
};

/**
 * Ámbito declarado por el backend (`portfolio_scope` de
 * data-engine/app/services/portfolio_scope.py) en llano: posiciones
 * `all_tenant`/`default_portfolio` y caja `account_included`/`excluded`.
 * Un valor desconocido se omite, nunca se pinta el enum crudo; sin ningún
 * valor conocido devuelve null y la superficie no pinta la fila.
 */
export function portfolioScopeLabel(
    scope: PortfolioScopeDeclaration | null | undefined,
    locale: 'es' | 'en' = 'es',
): string | null {
    if (!scope || typeof scope !== 'object') return null;
    const t = createTranslator(locale);
    const positions = typeof scope.positions === 'string' ? scope.positions.trim() : null;
    const cash = typeof scope.cash === 'string' ? scope.cash.trim() : null;
    const parts: string[] = [];
    if (positions === 'all_tenant') parts.push(t('labels.portfolioScope.allPositions'));
    if (positions === 'default_portfolio') parts.push(t('labels.portfolioScope.defaultPortfolio'));
    if (cash === 'account_included') parts.push(t('labels.portfolioScope.cashIncluded'));
    if (cash === 'excluded') parts.push(t('labels.portfolioScope.cashExcluded'));
    return parts.length ? parts.join(' · ') : null;
}

export function duplicateHoldingSymbols(holdings: ReadonlyArray<{ symbol: string }>): string[] {
    const counts = new Map<string, number>();
    for (const holding of holdings) {
        const symbol = holding.symbol.trim().toUpperCase();
        if (!symbol) continue;
        counts.set(symbol, (counts.get(symbol) ?? 0) + 1);
    }
    return [...counts.entries()]
        .filter(([, count]) => count > 1)
        .map(([symbol]) => symbol)
        .sort();
}
