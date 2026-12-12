import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { MODULES, TABS } from '../lib/research/research-views.ts';

/**
 * Coherencia mapa ↔ render de la ficha (regresión del fallo encontrado el
 * 10-dic-2026: #7299 movió moat/oportunidad/comparables a la pestaña Tesis
 * en el mapa, pero page.tsx seguía renderizándolos solo en Valoración; los
 * enlaces `?view=tesis#foso` caían en una pestaña sin esa sección).
 *
 * El mapa `MODULES` es el contrato: cada módulo con ancla tiene que
 * renderizarse como sección dentro de la rama de su pestaña en page.tsx.
 */
const PAGE = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

/** Trozo de page.tsx que compone las secciones de cada vista. */
function branchSlices(page: string): Record<string, string> {
    const marks: [string, string][] = [
        ['overview', "if (activeView === 'overview')"],
        ['valuation', "} else if (activeView === 'valuation')"],
        ['documents', '} else {'],
    ];
    const positions = marks.map(([view, mark]) => {
        const at = page.indexOf(mark, page.indexOf('let sections: TabSection[]'));
        assert.ok(at > 0, `rama de la vista ${view} localizada`);
        return [view, at] as [string, number];
    });
    const end = page.indexOf('const recentChangeCount');
    assert.ok(end > positions[positions.length - 1][1], 'fin del bloque de secciones localizado');
    const slices: Record<string, string> = {};
    for (let i = 0; i < positions.length; i++) {
        const [view, at] = positions[i];
        const next = i + 1 < positions.length ? positions[i + 1][1] : end;
        slices[view] = page.slice(at, next);
    }
    return slices;
}

describe('ficha: cada vista renderiza las secciones de su pestaña (mapa ↔ render)', () => {
    it('el "ver todas" del panel de noticias del Resumen apunta a la sección real en Fuentes', () => {
        assert.ok(PAGE.includes('<NewsEventsFlow') && PAGE.includes('inFicha'), 'las noticias viven en Fuentes con su flujo completo, sin enlace ver-todas');
        assert.ok(!PAGE.includes('href="#noticias"'), 'no queda el href="#noticias" roto');
    });

    it('los CTA específicos de auditoría y cambios aterrizan en su sección', () => {
        const sources = readFileSync('app/(root)/research/sources/page.tsx', 'utf8');
        assert.match(PAGE, /#tesis-actual`\}>\{t\('research\.fichaGenerateThesisForAudit'\)/);
        assert.match(sources, /#tesis-actual` : '\/research'\}>\s*\{t\('research\.sourcesPage\.generateThesis'\)/);
        assert.match(PAGE, /\?view=fuentes#cambios`\}\s*>\s*\{t\('research\.fichaViewAllChanges'\)/);
        assert.match(PAGE, /\?view=fuentes#documentos`\}>\{t\('research\.fichaImportSourcesFirst'\)/);
    });

    const slices = branchSlices(PAGE);
    const entryOfTab = new Map(TABS.map((tab) => [tab.key, tab.entry]));
    for (const mod of MODULES) {
        if (!('anchor' in mod)) continue;
        it(`${mod.key} (#${mod.anchor}) se renderiza en la vista ${entryOfTab.get(mod.tab)}`, () => {
            const branch = slices[entryOfTab.get(mod.tab)!];
            const inline = branch.includes(`id: '${mod.anchor}'`);
            const optional = branch.includes(`optionalSection('${mod.anchor}'`);
            assert.ok(inline || optional, `sección ${mod.anchor} presente en la rama de su pestaña`);
        });
        it(`${mod.key} (#${mod.anchor}) no se renderiza también en otra pestaña`, () => {
            for (const [view, branch] of Object.entries(slices)) {
                if (view === entryOfTab.get(mod.tab)) continue;
                const inline = branch.includes(`id: '${mod.anchor}'`);
                const optional = branch.includes(`optionalSection('${mod.anchor}'`);
                assert.ok(!inline && !optional, `sección ${mod.anchor} ausente de la vista ${view}`);
            }
        });
    }
});
