import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error node strip-types needs explicit extension.
import { buildAllocationSlices } from '../lib/portfolio-allocation.ts';
test('position weights use the same valued subset and helper as Resumen', () => {
 const src=readFileSync('components/portfolio/PortfolioHoldings.tsx','utf8');
 // Peso POR FILA sobre las posiciones abiertas: un Map por símbolo pisaba
 // el peso de BN en una cartera con el de BN en otra, y una fila cerrada
 // (cantidad 0, BABA vendida) diluía el denominador.
 assert.match(src,/openHoldings = currentHoldings.filter\(\(holding\) => holding.quantity !== 0\)/);
 assert.match(src,/valuedHoldings = openHoldings.filter/);
 assert.match(src,/!holding.valueMissing && !holding.valuationHold && holding.value !== null/);
 assert.doesNotMatch(src,/weights\.get\(holding\.symbol\)/);
 // i18n: la etiqueta vive en messages/<locale>/portfolio.json (clave colWeight, usada en dt y TableHead).
 assert.equal((src.match(/portfolio\.holdings\.colWeight/g) ?? []).length >= 3,true,'colWeight en dt móvil, detalle y TableHead');
 const dict=JSON.parse(readFileSync('lib/i18n/messages/es/portfolio.json','utf8'));
 // «Peso (posiciones)»: el peso es sobre las posiciones abiertas, no sobre
 // toda la cartera (caja incluida); el rótulo lo dice explícito.
 assert.equal(dict.holdings.colWeight,'Peso (posiciones)');
 // 4 superficies (movil, escritorio y sus detalles) leen el mismo helper.
 assert.equal((src.match(/weight\(holding\)/g) ?? []).length,4);
 const slices=buildAllocationSlices([{symbol:'GOOGL',value:249,gain:0,gainPercent:0},{symbol:'AAPL',value:201,gain:0,gainPercent:0},{symbol:'V',value:550,gain:0,gainPercent:0}]);
 assert.equal(slices.find((slice)=>slice.symbol==='GOOGL')?.percentage,24.9);
});
