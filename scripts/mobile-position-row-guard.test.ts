import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/**
 * Guard: fila de posición del resumen de inicio a 390 px (recorrido móvil).
 * Revisión del piloto sobre #3523: el NBSP solo no bastaba — la fila quedaba
 * apretada contra el badge y la pista de valor justo se partía por dentro.
 * El importe va intacto, y el punto baja con su etiqueta de peso cuando
 * ese bloque ya no cabe junto al importe.
 */

test('fila de posición: estructura de columnas y separador', () => {
    const src = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
    // Forma vigente: fila táctil con wrap y paddings nuevos.
    assert.ok(src.includes('flex min-h-[44px] flex-wrap items-center gap-x-2 gap-y-0.5 px-3 py-1.5 bg-gray-800 rounded-lg'), 'fila con flex-wrap y gap fijo');
    // 31-oct-2026 (medido en prod a 390px): con el importe como hermano ml-auto,
    // la suma de min-contents cabía y nunca había wrap: la columna encogía por
    // debajo del ancho del chip (~142px) y el chip pintaba encima del importe
    // (chip.right=196 > importe.left=144/163/182 en ASTS/BN/RKLB/UBER). El
    // importe ahora vive en la MISMA fila wrapping que el símbolo, así un
    // salto real lo baja de línea en vez de solaparse.
    assert.ok(src.includes('flex flex-wrap items-center justify-between gap-x-3 leading-5'), 'símbolo e importe en la misma fila wrapping');
    // Forma vigente: el importe va en font-mono con el tono del cambio.
    assert.ok(src.includes('font-mono ${changeToneClass(h.gainPercent)}'), 'importe en font-mono con su tono en la fila del símbolo');
    assert.ok(!src.includes('ml-auto text-right font-mono text-gray-300'), 'el importe ya no es un hermano ml-auto (causaba el solape medido en prod)');
    // Forma vigente: la columna izquierda ya no usa gap-1.
    assert.ok(src.includes('flex min-w-0 flex-1 flex-col'), 'columna izquierda con min-w-0 para que el flex-wrap decida bien');
    assert.ok(!src.includes('flex min-w-0 flex-wrap items-center gap-1'), 'min-w-0 en chips dejaba desbordar la pista VJ');
    // Contrato vigente (invertido a propósito): la pista VJ envuelve con
    // break-words — el nowrap empujaba la fila fuera de pantalla en móvil
    // (comentario en HomeFairValueHint). Legible: text-sm + tabular-nums.
    assert.ok(src.includes('min-w-0 break-words text-sm text-gray-300 tabular-nums'), 'pista VJ envuelve y es legible (diseno cartera)');
    // 18-nov-2026: la pista sube de 11 px a text-xs (suelo de lectura, lote resto
    // 11px); el invariante de este guard es el nowrap, no el tamaño.
    assert.ok(!src.includes('whitespace-nowrap text-[11px] text-gray-400'), 'la pista VJ no vuelve a 11 px');
    const valueGroup = src.match(/<span className="([^"]+)">\s*<span className="([^"]+)">\{formatMoney\(h\.value, h\.baseCurrency\)\}<\/span>\s*\{holdingWeights\.has\(h\) \? \(\s*<span className="([^"]+)">\s*\{'\\u00b7\\u00a0'\}\{t\('home\.portfolio\.weightExcludingCash', \{\s*weight: formatPercent\(holdingWeights\.get\(h\),/);
    assert.ok(valueGroup, 'el importe y el peso localizado son dos piezas separadas');
    for (const token of ['flex', 'flex-wrap', 'min-w-0', 'max-w-full']) assert.ok(valueGroup[1].split(/\s+/).includes(token));
    assert.ok(valueGroup[2].split(/\s+/).includes('whitespace-nowrap'), 'importe completo, incluida la divisa');
    assert.ok(valueGroup[3].split(/\s+/).includes('min-w-0'), 'el peso largo puede envolver dentro de su bloque');
});

test('badge DCA de la fila no se encoge (shrink-0)', () => {
    const src = readFileSync('components/portfolio/HoldingSignals.tsx', 'utf8');
    assert.ok(src.includes('inline-flex shrink-0 items-center rounded border'), 'DcaLevelChip con shrink-0');
});
