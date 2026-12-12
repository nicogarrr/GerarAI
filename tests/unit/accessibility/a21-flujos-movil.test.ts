import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const src = (p: string) => readFileSync(p, 'utf8');

// A21 móvil/flujos actuando como usuario real: la oportunidad DCA no se podía
// abrir, los checkbox de lote de Alertas medían 20 px pelados, las tablas de
// Fiscalidad/DCA y las pestañas deslizaban sin anunciarlo (scrollbar oculta),
// el nodo del grafo medía 10-32 px y /search abría el teclado sobre los
// resultados al llegar desde la paleta.
describe('flujos móvil: destinos tocables y scroll anunciado', () => {
    it('la tarjeta del radar DCA enlaza a la ficha con objetivo de 44 px', () => {
        const radar = src('components/proPicks/RadarDcaView.tsx');
        expect(radar).toContain('href={`/research/${encodeURIComponent(item.ticker)}`}');
        expect(radar).toContain('inline-flex min-h-11 flex-wrap items-center');
        for (const file of [
            'components/proPicks/unified/OpportunitiesView.tsx',
            'components/proPicks/unified/TrackingView.tsx',
        ]) {
            expect(src(file), file).toContain('inline-flex min-h-11 items-center text-xs');
        }
    });

    it('los checkbox de lote de Alertas tienen objetivo de 44x44', () => {
        const list = src('components/alerts/AlertsList.tsx');
        expect(list.match(/min-h-11 min-w-11 shrink-0 cursor-pointer/g)?.length).toBe(2);
        expect(list).not.toContain('className="ml-3 size-5 shrink-0 self-center"');
    });

    it('tablas y pestañas que deslizan lo anuncian (scroll-affordance-x)', () => {
        expect(src('components/taxes/FilingSections.tsx').match(/scroll-affordance-x/g)?.length).toBe(2);
        expect(src('components/taxes/TaxHarvestView.tsx')).toContain('scroll-affordance-x');
        expect(src('components/proPicks/DcaBacktestPanel.tsx')).toContain('scroll-affordance-x');
        const taxes = src('components/taxes/TaxesView.tsx');
        expect(taxes).toContain('scroll-affordance-x flex w-full');
        expect(taxes).not.toContain('[scrollbar-width:none]');
        const hub = src('components/knowledge/KnowledgeHubTabs.tsx');
        expect(hub).toContain('scroll-affordance-x');
        expect(hub).not.toContain('[scrollbar-width:none]');
    });

    it('el nodo del grafo tiene objetivo invisible y el lienzo no secuestra el horizontal', () => {
        const canvas = src('components/knowledge-graph/KnowledgeGraphCanvas.tsx');
        expect(canvas).toContain('data-testid={`kg-hit-${node.id}`}');
        expect(canvas).toContain('r={Math.max(node.radius, 18)}');
        expect(canvas).toContain('h-[clamp(280px,58dvh,620px)]');
        expect(canvas).not.toContain('clamp(360px,58dvh,620px)');
    });

    it('/search no abre el teclado al llegar', () => {
        expect(src('app/(root)/search/page.tsx')).not.toContain('<Input autoFocus');
    });
});
