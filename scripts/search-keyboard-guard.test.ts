import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
test('company results take the default cmdk selection unless an exact route or command matches',()=>{
 const s=readFileSync('components/SearchCommand.tsx','utf8')+readFileSync('components/SearchCommandDialog.tsx','utf8');
 assert.ok(s.includes('value={`stock:${stock.symbol}`}'));
 // El valor por defecto prioriza coincidencias exactas y, si no las hay,
 // el primer valor visible de empresa antes de la ruta general.
 assert.match(s, /value:selectedValue \|\| \(exactCommand \?[^\n]*exactNavItem \? `ir:\$\{exactNavItem\.item\.href\}`[^\n]*displayStocks\[0\] \? `stock:\$\{displayStocks\[0\]\.symbol\}`[^\n]*visibleRoutes\[0\]\?\.items\[0\]/);
 assert.match(s, /routesFirst = Boolean\(exactNavItem\) && !exactCommand/);
 assert.ok(s.includes('value={`ir:${item.href}`}'));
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
