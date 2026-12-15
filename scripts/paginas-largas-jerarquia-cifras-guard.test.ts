import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');

/**
 * Descubrir e Investigación eran páginas de scroll sin fin con todas las
 * cifras al mismo tamaño: en Descubrir, veinte filas de recomendaciones
 * antes de llegar al mercado; en Investigación, precio y margen en text-xs
 * junto a la meta secundaria. Este guard pina el arreglo: hub con Top 5 y
 * enlace a la selección completa, tarjetas densas y jerarquía de cifras
 * (precio y margen mandan, la meta acompaña).
 */
test('Descubrir: Top 5 en el hub, la selección completa vive en /propicks', () => {
    const recommendations = read('components/discover/DiscoverRecommendations.tsx');
    assert.match(recommendations, /limit: 5, minScore: 70/, 'Descubrir muestra cinco recomendaciones, no veinte');
    assert.ok(!recommendations.includes('limit: 20'), 'veinte filas volvían la página un scroll sin fin');
    assert.match(recommendations, /href="\/propicks"/, 'la selección completa sigue a un toque');
    assert.match(recommendations, /text-2xl font-bold tabular-nums/, 'la nota sigue siendo la cifra protagonista');
});

test('Descubrir: margen y variación mandan en Ideas y mercado', () => {
    const ideas = read('components/discover/DiscoverIdeasBlock.tsx');
    assert.match(ideas, /text-xl font-bold tabular-nums/, 'el margen de seguridad es la cifra de decisión');
    const market = read('components/discover/DiscoverMarketBlock.tsx');
    assert.match(market, /font-mono text-lg font-bold tabular-nums/, 'la variación del mover manda sobre el nombre');
});

test('Descubrir: tarjetas de herramientas en una fila, sin bloque de icono suelto', () => {
    const page = read('app/(root)/discover/page.tsx');
    // Las tarjetas de herramientas son ahora el índice real del hub
    // (HubChildren sobre NAV_SECTIONS, sin curaduría que esconda ninguno).
    assert.match(page, /<HubChildren hubHref="\/discover" \/>/, 'el índice del hub es el índice real del lateral');
    assert.ok(!page.includes('mb-8'), 'la cabecera y los bloques no regalan dos filas de aire');
});

test('Investigación: precio y margen mandan, la meta acompaña', () => {
    const page = read('app/(root)/research/page.tsx');
    assert.match(page, /font-mono text-lg font-bold tabular-nums/, 'el precio es la cifra protagonista de la tarjeta');
    assert.match(page, /text-base font-bold tabular-nums/, 'el margen manda sobre versión y capas');
    assert.match(page, /font-mono text-sm font-semibold tabular-nums/, 'la variación acompaña al precio, no compite con la meta');
    // Nada se pierde al compactar: versión, capas y fecha de sesión siguen.
    assert.match(page, /research\.layersAvailable/, 'las capas siguen visibles como meta');
    assert.match(page, /research\.sessionDate/, 'la fecha de sesión sigue visible como meta');
});

test('Investigación: orden y conteo comparten fila', () => {
    const page = read('app/(root)/research/page.tsx');
    assert.match(page, /flex flex-wrap items-center justify-between gap-x-4/, 'orden y conteo en una fila, no en dos');
});
