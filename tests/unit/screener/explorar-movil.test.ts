import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Guardia de regresión (retest móvil 19-dic-2026, Explorar 6,5 a ~390 px):
// nombres de empresa truncados, motivo estrecho junto a la puntuación y
// chips de filtros con scroll horizontal que escondía opciones fuera de
// pantalla. jsdom no hace layout: se fija el contrato de clases, como en
// vista-tabs-mobile.test.ts. Escritorio (sm/md+) conserva su presentación.
const source = (path: string) => readFileSync(path, 'utf8');

describe('Explorar en móvil: nombres enteros y texto a ancho completo', () => {
    it('ProPicks en /discover: nombre sin truncar y motivo bajo la puntuación', () => {
        const reco = source('components/discover/DiscoverRecommendations.tsx');
        expect(reco).not.toContain('block truncate');
        expect(reco).toContain('block wrap-anywhere text-sm text-gray-400');
        // Motivo/confianza ocupan las dos columnas en móvil y vuelven a la
        // columna del nombre desde sm.
        expect(reco).toContain('col-span-2 min-w-0 sm:col-span-1');
        expect(reco).toContain('grid grid-cols-[minmax(0,1fr)_auto]');
    });

    it('movers de /discover: nombre entero envolviendo, sin truncate', () => {
        const mover = source('components/discover/MoverName.tsx');
        expect(mover).not.toContain('truncate');
        expect(mover).toContain('min-w-0 flex-1');
        expect(mover).toContain('wrap-anywhere text-sm text-gray-400');
    });

    it('tabla de empresas /screener: nombre entero en tarjeta, truncado solo md+', () => {
        const page = source('app/(root)/screener/page.tsx');
        expect(page).not.toContain('max-w-[55vw] truncate');
        expect(page).toContain('flex-1 wrap-anywhere text-right');
        expect(page).toContain('md:max-w-[220px] md:flex-none md:truncate md:text-left');
    });

    it('subidas/bajadas/activas: nombre entero en móvil, truncado solo md+', () => {
        const movers = source('components/market/MoversTable.tsx');
        expect(movers).not.toContain('max-w-44 truncate');
        expect(movers).toContain('wrap-anywhere text-sm text-gray-400 md:ml-0 md:max-w-56 md:truncate');
    });
});

describe('filtros de Explorar sin scroll horizontal en móvil', () => {
    it('presets y catálogo de métricas envuelven; ningún chip queda fuera', () => {
        const workspace = source('components/screeners/ScreenersWorkspace.tsx');
        expect(workspace).not.toContain('flex-nowrap gap-2 overflow-x-auto');
        expect(workspace.match(/className="mt-3 flex flex-wrap gap-2"/g)).toHaveLength(2);
        // Un chip con etiqueta larga envuelve dentro de su pastilla en vez
        // de empujar la fila fuera del viewport (360-430 px).
        expect(workspace).toContain('min-w-0 max-w-full');
        expect(workspace).toContain('max-w-full items-center wrap-anywhere');
    });
});
