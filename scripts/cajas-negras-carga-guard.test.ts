import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

/**
 * Guard: ninguna caja de carga de la ficha ni de Watchlist puede ser un
 * rectángulo oscuro vacío (solo animate-pulse/aria-label, sin texto ni
 * líneas visibles): en pantalla se lee como caja negra rota mientras el
 * streaming tarda. Toda reserva lleva etiqueta visible o líneas esqueleto,
 * conservando su altura para no introducir CLS.
 */
describe('cajas de carga con contenido visible (ficha y Watchlist)', () => {
    it('la ficha no usa fallbacks vacíos de altura fija', () => {
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        assert.ok(!page.includes('fallback={<div className="h-80 animate-pulse'), 'vistazo rápido con etiqueta visible');
        assert.ok(!page.includes('fallback={<div className="h-28 animate-pulse'), 'dividendos finanzas con etiqueta visible');
        assert.ok(!page.includes('animate-pulse rounded-xl border border-gray-800 bg-surface-1`} style='), 'dividendos resumen con etiqueta visible');
    });
    it('el esqueleto de cabecera rellena decisión y gráfico', () => {
        const skeleton = readFileSync('components/research/CompanyHeaderQuoteSkeleton.tsx', 'utf8');
        assert.ok(!skeleton.includes('h-[220px] rounded-xl border border-gray-800 bg-surface-1 xl:hidden" />'), 'reserva de decisión no vacía');
        assert.ok(!skeleton.includes('h-[400px] rounded-xl border border-gray-800 bg-surface-1" />'), 'reserva del gráfico no vacía');
    });
    it('el placeholder del gráfico dice que está cargando', () => {
        const workspace = readFileSync('components/research/CompanyTechnicalWorkspace.tsx', 'utf8');
        assert.ok(workspace.includes(">{t('research.chart.loadingAria')}</p>"), 'etiqueta de carga visible, no solo aria-label');
    });
    it('Watchlist reserva el resumen con título y estado, no caja vacía', () => {
        const page = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
        assert.ok(!page.includes('const overviewSlot = <div aria-hidden="true"'), 'overviewSlot no es un div vacío');
        assert.ok(page.includes('aria-busy="true" aria-label={t(\'watchlist.page.overview.riskTitle\')}'), 'overviewSlot anuncia título y carga');
    });
});
