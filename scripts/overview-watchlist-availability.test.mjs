import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { test } from 'node:test';

const component = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
const action = readFileSync('lib/actions/home-overview.actions.ts', 'utf8');
const route = readFileSync('app/api/home/watchlist/route.ts', 'utf8');
const sections = readFileSync('lib/home/use-home-sections.ts', 'utf8');
const decoder = readFileSync('lib/home/read-section.ts', 'utf8');
const source = `${component}\n${action}\n${sections}`;

test('inicio preserves watchlist availability instead of silently returning an empty list', () => {
    assert.match(source, /const \{ items, unavailable \} = await timed\('state', \(\) => getWatchlistState\(\)\)/);
    assert.match(route, /if \(preview\.unavailable\) throw new Error\(/);
    assert.doesNotMatch(source, /\bgetWatchlist\(/);
    assert.match(decoder, /value\.unavailable === false/);
    assert.match(source, /setWatchlistError\(result\.error\)/);
    assert.match(component, /<InlineSectionError message=\{watchlistError\} onRetry=\{\(\) => retrySection\('watchlist'\)\}/);
});

test('inicio watchlist etiqueta los cierres con su fecha, como /watchlist', () => {
    // Contrato F358 ampliado (19 oct 2026, CGEO.L): la vista previa del
    // inicio usa el MISMO cierre datado que /watchlist, Movers y Mercado
    // (/api/market/changes) salvo cotización realmente viva — antes se
    // quedaba con el cierre de la cadena Yahoo y mostraba otra fecha y
    // otro cambio para el mismo símbolo.
    // Misma regla con batch + presupuesto (2026-11-11): cierres datados en
    // paralelo, la cotización manda solo si es realmente 'live' y el cierre
    // datado se etiqueta 'close' con su fecha.
    assert.match(source, /fetchDatedChanges\(pageSymbols\)/);
    assert.match(source, /entry && entry\.priceKind === 'live'[\s\S]{0,40}undefined[\s\S]{0,80}datedChanges\[/);
    assert.match(source, /priceKind: 'close',\s*\n\s*priceAsOf: dated\.date,/);
    assert.match(readFileSync('lib/watchlist/read-budget.ts', 'utf8'), /WATCHLIST_ROW_BUDGET_MS = 3000/);
    assert.match(action, /import \{ WATCHLIST_ROW_BUDGET_MS, withinBudget \} from '@\/lib\/watchlist\/read-budget'/);
    assert.match(action, /await withinBudget\([\s\S]{0,220}?WATCHLIST_ROW_BUDGET_MS,/);
    assert.match(source, /stock\.priceKind === 'close'/);
    assert.match(source, /formatMarketDate\(stock\.priceAsOf\)/);
    assert.match(source, /home\.watchlist\.closeNoDate/);
    const dict = JSON.parse(readFileSync('lib/i18n/messages/es/home.json', 'utf8'));
    assert.equal(dict.watchlist.closeNoDate, 'Cierre sin fecha de la fuente');
});
