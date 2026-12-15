import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
const src = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
test('la fecha de cierre móvil queda visible en la celda de precio, sin elipsis', () => {
 const price = src.match(/<TableCell data-col="price"[\s\S]*?<\/TableCell>/)?.[0];
 assert.ok(price, 'la celda de precio existe en la tabla responsiva');
 assert.match(price, /const parts = \[\s*stock\.priceKind === 'close'[^\n]*t\('watchlist\.page\.closeOn', \{ date: formatMarketDate\(stock\.priceAsOf\) \}\)/);
 const visible = price.match(/return parts\.length \? <div className=\{`([^`]+)`\}[^\n]*>\{parts\.join\(' · '\)\}<\/div>/);
 assert.ok(visible, 'el cierre se lee en pantalla, no solo en el title');
 assert.match(visible[1], /\bbreak-words\b/);
 assert.doesNotMatch(visible[1], /\b(?:truncate|text-ellipsis|whitespace-nowrap|line-clamp-\d+)\b/);
});

test('la fecha de cierre se formatea como fecha de mercado, no como ISO cruda', () => {
 assert.match(src, /stock\.priceAsOf \? t\('watchlist\.page\.closeOn', \{ date: formatMarketDate\(stock\.priceAsOf\) \}\)/);
 assert.doesNotMatch(src, /\{date: stock\.priceAsOf\}/);
});
