import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
    WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS,
    WATCHLIST_MONITOR_TIMEOUT_MS,
    WATCHLIST_ROW_BUDGET_MS,
    WATCHLIST_THESIS_COVERAGE_TIMEOUT_MS,
    watchlistMonitorBudgetMs,
} from '@/lib/watchlist/read-budget';

// Re-test escritorio 20-dic-2026 (Watchlist 6/10): primera carga con
// «Valoración no disponible» y columnas vacías; al recargar, 56 empresas
// y 10 con valoración publicable. Causa: el slot cortaba a los 7,5 s
// fijos, pero 56 símbolos son 5 lotes de 12 a concurrencia 3 (2 oleadas)
// y la segunda oleada ni empezaba antes del corte. El presupuesto debe
// derivarse de la planificación (oleadas de primer intento + oleadas del
// reintento partido), no ser un fijo pensado para una sola oleada.
describe('watchlistMonitorBudgetMs (presupuesto según tamaño de lista)', () => {
    it('una oleada (hasta 36 símbolos) conserva el presupuesto de siempre', () => {
        expect(watchlistMonitorBudgetMs(0)).toBe(WATCHLIST_MONITOR_TIMEOUT_MS);
        expect(watchlistMonitorBudgetMs(1)).toBe(WATCHLIST_MONITOR_TIMEOUT_MS);
        expect(watchlistMonitorBudgetMs(36)).toBe(WATCHLIST_MONITOR_TIMEOUT_MS);
        expect(WATCHLIST_MONITOR_TIMEOUT_MS).toBe(WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS * 2);
    });

    it('56 símbolos: cubre las dos oleadas y su reintento partido, no corta a 7,5 s', () => {
        // 5 lotes -> 2 oleadas de primer intento + 2 de mitades.
        expect(watchlistMonitorBudgetMs(56)).toBe(WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS * 4);
        expect(watchlistMonitorBudgetMs(56)).toBeGreaterThan(WATCHLIST_MONITOR_TIMEOUT_MS);
        // 37 ya es segunda oleada: tampoco cabe en el fijo.
        expect(watchlistMonitorBudgetMs(37)).toBeGreaterThan(WATCHLIST_MONITOR_TIMEOUT_MS);
    });

    it('crece con la lista y nunca baja del presupuesto base', () => {
        const sizes = [12, 36, 56, 72, 120, 240];
        const budgets = sizes.map(watchlistMonitorBudgetMs);
        for (let i = 1; i < budgets.length; i += 1) {
            expect(budgets[i]).toBeGreaterThanOrEqual(budgets[i - 1]);
        }
        expect(budgets[0]).toBe(WATCHLIST_MONITOR_TIMEOUT_MS);
    });
});

// Misma ronda: la tabla era más ancha que el viewport de 1920 px y la
// última columna salía cortada. En layout automático las 11 columnas
// piden su min-content; en xl debe ser fija, con anchos proporcionales
// que sumen el 100 % y <col> con data-col para que el selector de
// columnas los oculte con sus celdas. Bajo xl sigue tarjeta (block).
describe('tabla Watchlist sin corte horizontal en xl', () => {
    const page = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');

    it('layout fijo solo en xl, tarjeta apilada debajo', () => {
        expect(page).toContain('className="block xl:table xl:table-fixed');
    });

    it('los anchos de columna suman 100 % y cada métrica lleva data-col', () => {
        const colgroup = page.match(/<colgroup[\s\S]*?<\/colgroup>/)?.[0] ?? '';
        const widths = [...colgroup.matchAll(/width: '(\d+)%'/g)].map((m) => Number(m[1]));
        expect(widths).toHaveLength(11);
        expect(widths.reduce((sum, w) => sum + w, 0)).toBe(100);
        for (const column of ['price', 'fairValue', 'change', 'ret1m', 'ret1y', 'range52w', 'marketCap', 'pe', 'analyst', 'earnings']) {
            expect(colgroup).toContain(`<col data-col="${column}"`);
        }
    });

    it('el slot del monitor espera el presupuesto por tamaño, no el fijo', () => {
        expect(page).toContain('watchlistMonitorBudgetMs(symbolCount) + 500');
        expect(page).toContain('symbolCount={watchlistItems.length}');
    });
});

// Cobertura de tesis: sin tope propio caía en el global de
// researchRequest (15 s + reintento) pero el slot cortaba a los 3 s de
// fila y declaraba «no disponible» una respuesta que llegaba después.
describe('cobertura de tesis con presupuesto propio', () => {
    it('el tope supera el de fila y el slot lo espera con margen de entrega', () => {
        expect(WATCHLIST_THESIS_COVERAGE_TIMEOUT_MS).toBeGreaterThan(WATCHLIST_ROW_BUDGET_MS);
        const page = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
        expect(page).toContain('boundedSlot(promise, WATCHLIST_THESIS_COVERAGE_TIMEOUT_MS + 500)');
    });
});
