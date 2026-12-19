import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

/**
 * Guard: la cabecera de la ficha (#grafico) llega por streaming (Suspense de
 * CompanyHeaderQuote). Si el fallback no reserva la altura final, la página
 * salta bajo los ojos del usuario cuando se resuelve (~487px en móvil,
 * medido en el trace de Browser E2E del 2026-10-19). El fallback debe ser el
 * skeleton estructural que replica cotización + métricas + gráfico, nunca un
 * bloque bajo genérico. En las vistas secundarias (CompanyHeaderQuote
 * compact) la reserva va con compact={activeView !== 'overview'}, espejo del
 * componente real: la reserva completa (~690px) colapsaba ~600px al llegar el
 * streaming (CLS 0.22-0.26 medido en prod a 390x844, 17-nov-2026).
 */
describe('ficha: el fallback de la cotización reserva la altura final (sin CLS)', () => {
    it('page.tsx usa CompanyHeaderQuoteSkeleton compact como fallback del Suspense', () => {
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        assert.ok(
            // El esqueleto va dentro de #grafico (ancla del comando GP) para que la ancla exista mientras carga.
            // Forma vigente: el skeleton declara su etiqueta de carga.
            page.includes("fallback={<div id=\"grafico\" className=\"scroll-mt-6\"><CompanyHeaderQuoteSkeleton compact={activeView !== 'overview'} label={t('common.states.loading')} withDecision={activeView === 'overview' && Boolean(snapshot.latest_thesis)} /></div>}"),
            'el Suspense de #grafico reserva la variante compacta en vistas secundarias, espejo del componente real',
        );
        assert.ok(
            !page.includes('h-40 animate-pulse rounded bg-gray-900/60'),
            'el fallback bajo genérico (h-40) no vuelve',
        );
    });
    it('DeferredResearchSection reserva altura sin fingir otra cabecera', () => {
        const deferred = readFileSync('components/research/DeferredResearchSection.tsx', 'utf8');
        // La reserva completa es de la cabecera (#grafico), no de cada
        // sección: reutilizarla apilaba falsas cotizaciones/gráficos al
        // cambiar de pestaña. La sección reserva altura comparable con un
        // panel genérico.
        assert.ok(
            deferred.includes('fallback={<ResearchSectionSkeleton />}'),
            'las secciones diferidas usan su propio skeleton de sección',
        );
        const source = ts.createSourceFile('DeferredResearchSection.tsx', deferred, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
        const usesQuoteSkeleton = (node: ts.Node): true | undefined => {
            if (ts.isIdentifier(node) && node.text === 'CompanyHeaderQuoteSkeleton') return true;
            return ts.forEachChild(node, usesQuoteSkeleton);
        };
        assert.ok(!usesQuoteSkeleton(source), 'ninguna sección diferida finge el skeleton de cotización');
        assert.ok(deferred.includes('min-h-[40rem]'), 'la reserva de altura de sección se mantiene');
    });
    it('el skeleton reserva cotización, tira de métricas y el hueco del gráfico', () => {
        const skeleton = readFileSync('components/research/CompanyHeaderQuoteSkeleton.tsx', 'utf8');
        assert.ok(skeleton.includes('h-[40rem]') && skeleton.includes('sm:h-[44rem]') && skeleton.includes('xl:h-[49rem]'), 'reserva el gráfico con la geometría final (lienzo+cabecera+conmutador+lectura+rangos), igual que CompanyTechnicalWorkspace');
        assert.ok(skeleton.includes('grid-cols-2') && skeleton.includes('sm:grid-cols-4'), 'replica la tira de métricas (2 cols móvil / 4 sm+)');
        assert.ok(skeleton.includes('animate-pulse'), 'sigue siendo un skeleton con pulso');
        assert.ok(!skeleton.includes("'use client'"), 'el skeleton no necesita cliente');
        assert.ok(skeleton.includes('compact'), 'la variante compacta existe (vistas secundarias de la ficha)');
    });
    it('el placeholder del gráfico dinámico reserva la geometría final', () => {
        const workspace = readFileSync('components/research/CompanyTechnicalWorkspace.tsx', 'utf8');
        assert.ok(workspace.includes('h-[40rem]') && workspace.includes('sm:h-[44rem]') && workspace.includes('xl:h-[49rem]'), 'CompanyTechnicalWorkspace reserva ~640/704/784px al cargar el chunk, no 400px');
        assert.ok(!workspace.includes('h-[400px]'), 'la reserva corta de 400px no vuelve');
    });
});
