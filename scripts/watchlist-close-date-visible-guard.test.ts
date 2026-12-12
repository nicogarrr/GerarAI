import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
const src = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
test('la fecha de cierre móvil se puede leer completa, sin elipsis', () => {
 const date = src.match(/<p className="([^"]+)">\s*\{stock\.priceKind === 'close' && stock\.priceAsOf \? `\$\{formatMarketDate\(stock\.priceAsOf\)\}/);
 assert.ok(date, 'fecha de cierre existe en la fila (tabla responsiva única)');
 assert.ok(!date[1].split(/\s+/).includes('truncate'), 'una fecha es procedencia financiera, no texto decorativo');
});

test('la fecha de cierre se formatea en es-ES de mercado, no como ISO cruda', () => {
 const occurrences = src.match(/formatMarketDate\(stock\.priceAsOf\)/g) ?? [];
 assert.equal(occurrences.length, 2, 'fecha de cierre formateada en fila y base del objetivo, nunca ISO cruda');
});
