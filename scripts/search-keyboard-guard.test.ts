import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
test('company results participate in cmdk selection before section shortcuts',()=>{
 const s=readFileSync('components/SearchCommand.tsx','utf8')+readFileSync('components/SearchCommandDialog.tsx','utf8');
 assert.ok(s.includes('value={`stock:${stock.symbol}`}'));
 // La seleccion por defecto se deriva en commandProps.value (comando exacto >
 // recientes > primer resultado > ticker directo), no se fija al llegar la
 // respuesta: el primer resultado de acciones es el Enter por defecto.
 assert.ok(s.includes('displayStocks[0] ? `stock:${displayStocks[0].symbol}`'));
 assert.ok(s.indexOf('value={`stock:${stock.symbol}`}') < s.indexOf('value={`ir ${label}`}'));
 assert.ok(s.includes('label: t(item.labelKey)'));
 assert.ok(s.includes('commandProps={{shouldFilter:false'));
 assert.ok(!s.includes('onClick={() => handleSelectStock'));
});
test('unsupported search input returns empty success before network request',()=>{
 const s=readFileSync('lib/actions/finnhub.actions.ts','utf8');
 const body=s.slice(s.indexOf('export const searchStocksWithStatus'));
 // La consulta se normaliza (BRK/B -> BRK.B, #8318) antes de ir al proveedor;
 // el corte de entrada no soportada sigue antes de cualquier red.
 assert.ok(body.indexOf('query.length > 120')<body.indexOf('searchStocksOrThrow(normalizedQuery)'));
 assert.ok(body.includes("return { status: 'ok', stocks: [] }"));
});
