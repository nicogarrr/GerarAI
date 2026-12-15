import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { test } from 'node:test';

const watchlist = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
const research = readFileSync('app/(root)/research/page.tsx', 'utf8');

function assertWatchlistParallelStreaming(watchlist) {
    assert.doesNotMatch(watchlist, /await fetchDatedChanges/);
    assert.doesNotMatch(watchlist, /await getWatchlistMonitor/);
    // #3255 (A9) añade el contexto FX de la cartera en el mismo Promise.all: sigue en paralelo.
    assert.match(watchlist, /Promise\.all\(\[(ssr\.measure\('state', \(\) => getWatchlistState\(\)\)|getWatchlistState\(\)), searchParams(, (ssr\.measure\('fx', \(\) => getPortfolioFxContext\(userId\)\)|getPortfolioFxContext\(userId\)))?(, (ssr\.measure\('coverage', \(\) => getWatchlistThesisCoverage\(\)\)|getWatchlistThesisCoverage\(\)))?\]\)/);
    // Las lecturas SE LANZAN como promesas compartidas antes de su join: si
    // volvieran a crearse tras un await o dentro del join, vuelve la cadena.
    const state = watchlist.indexOf('getWatchlistState()), searchParams');
    const datedStart = watchlist.indexOf('const datedChangesPromise = fetchDatedChanges(');
    // Forma vigente (#9200): el monitor de la lista entera se lanza justo tras
    // el batch de estado y `monitorPromise` es su alias, no una nueva lectura.
    const monitorStart = watchlist.indexOf('const wholeListMonitorPromise = getWatchlistMonitor(');
    const monitorAlias = watchlist.indexOf('const monitorPromise = wholeListMonitorPromise;');
    const join = watchlist.indexOf('const [datedChanges, monitorData, initialBasics]');
    // (la promesa de basics por símbolo se construye tras ese batch; el contrato
    // de la cascada es sobre dated changes + monitor, lanzadas ya en vuelo)
    assert.ok(state > -1 && datedStart > state && monitorStart > state, 'dated changes y monitor deben lanzarse tras conocer los símbolos');
    assert.ok(monitorAlias > monitorStart && monitorAlias < join, 'el alias monitorPromise existe y no lanza otra lectura');
    assert.ok(join > datedStart && join > monitorStart, 'las lecturas deben lanzarse ANTES de su join: si no, vuelve la cadena serial');
    // Las dos se lanzan de forma síncrona, una tras otra, y ANTES del await del
    // batch de basics: si un await se cuela entre ellas (o ambas se mueven
    // después del batch), dated/monitor dejan de solaparse con el resto.
    const first = Math.min(datedStart, monitorStart);
    const second = Math.max(datedStart, monitorStart);
    // ÚNICA espera permitida entre lanzamientos: en orden «añadido» la
    // cabecera lee el monitor acotado (800 ms) antes de pintar el resumen;
    // la lectura sigue en vuelo para las filas. Cualquier otro await
    // reintroduce la cadena.
    const between = watchlist.slice(first, second).replace(/sort === 'added' && watchlistItems\.length > 1[\s\S]*?: null;/, '');
    assert.doesNotMatch(between, /await\s/, 'no puede haber un await entre el lanzamiento de dated changes y el de monitor');
    const basicsStart = watchlist.indexOf("const basicsPromises = pageItems.map(");
    assert.ok(datedStart < basicsStart && monitorStart < basicsStart && basicsStart < join, 'los tres lanzamientos deben preceder a la espera acotada');
    assert.doesNotMatch(watchlist.slice(second, basicsStart), /await\s/);
    // IAW-03: only monitor-dependent sorts wait for the monitor. Others
    // keep their ordering and stream monitor decorations from the same read.
    assert.match(watchlist, /const metricSort = sort !== 'added' && sort !== 'symbol';/);
    assert.match(watchlist, /case 'earnings': return stock\.monitor\?\.next_earnings_date \?\? null;/);
    assert.match(watchlist, /const allBasics = Promise\.all\(basicsPromises\);/);
    // Join vigente (#9200): las tres ramas esperan las promesas ya lanzadas
    // (boundedSlot/withinBudget acotan la espera, no la lectura).
    assert.match(watchlist, /await ssr\.measure\('dated-monitor-basics', \(\) => Promise\.all\(\[/);
    assert.match(watchlist, /metricSort \? boundedSlot\(datedChangesPromise\)/);
    assert.match(watchlist, /const monitorSort = \['fairValue', 'ret1m', 'ret1y', 'range52w', 'earnings'\]\.includes\(sort\);/);
    assert.match(watchlist, /monitorSort \? readMonitorSlot\(monitorPromise\) : Promise\.resolve/);
    assert.match(watchlist, /async function readMonitorSlot[^\n]*\{[\s\S]*?return await boundedSlot\(promise, WATCHLIST_MONITOR_TIMEOUT_MS \+ 500\)/);
    assert.match(watchlist, /render\(await readMonitorSlot\(promise\)\)/);
    assert.match(watchlist, /metricSort \? withinBudget\(allBasics, 4000\)/);
    assert.match(watchlist, /<BasicsRowStream promise=\{basicsPromises\[index\]\} render=\{row\}/);
    assert.match(watchlist, /monitorSort \? render\(monitorData\) : <Suspense fallback=\{fallback\}><MonitorStockStream promise=\{monitorPromise\} render=\{render\}/);
}

test('watchlist starts shared reads in parallel, streams independent sorts and awaits monitor for dependent sorts', () => {
    assertWatchlistParallelStreaming(watchlist);
});

test('waterfall guard rejects monitor and sorting regressions', () => {
    const mutants = [
        watchlist.replace('const datedChangesPromise = fetchDatedChanges(', 'const datedChangesPromise = await fetchDatedChanges('),
        watchlist.replace('const wholeListMonitorPromise = getWatchlistMonitor(', 'const wholeListMonitorPromise = await getWatchlistMonitor('),
        watchlist.replace('monitorSort ? readMonitorSlot(monitorPromise)', 'true ? readMonitorSlot(monitorPromise)'),
        watchlist.replace('monitorSort ? readMonitorSlot(monitorPromise)', 'metricSort ? readMonitorSlot(monitorPromise)'),
        watchlist.replace("'range52w', 'earnings'].includes(sort)", "'range52w'].includes(sort)"),
        watchlist.replace('boundedSlot(promise, WATCHLIST_MONITOR_TIMEOUT_MS + 500)', 'boundedSlot(promise)'),
        watchlist.replace('render(await readMonitorSlot(promise))', 'render(await boundedSlot(promise))'),
        watchlist.replace('const allBasics = Promise.all(basicsPromises);', 'const allBasics = await Promise.all(basicsPromises);'),
        watchlist.replace('metricSort ? withinBudget(allBasics, 4000)', 'true ? withinBudget(allBasics, 4000)'),
        watchlist.replace('promise={basicsPromises[index]}', 'promise={basicsPromises[0]}'),
        watchlist.replace("sort !== 'added' && sort !== 'symbol'", "sort !== 'added' && sort !== 'symbol' && sort !== 'earnings'"),
        watchlist.replace('promise={monitorPromise}', 'promise={Promise.resolve({items:{}})}'),
        watchlist.replace("case 'earnings': return stock.monitor?.next_earnings_date ?? null;", "case 'earnings': return null;"),
    ];
    for (const mutant of mutants) {
        assert.notEqual(mutant, watchlist, 'mutation must actually change source');
        assert.throws(() => assertWatchlistParallelStreaming(mutant));
    }
});

test('research starts user context before awaiting the dashboard', () => {
    const ctx = research.indexOf('const userContext');
    // Forma vigente: la llamada va partida en varias líneas y envuelta en
    // retryOnceOnUnavailable; se pinea el ORDEN, no la cadena literal.
    const dash = research.indexOf("await ssr.measure('dashboard'");
    assert.ok(ctx > 0 && dash > ctx, 'userContext debe lanzarse antes de esperar el dashboard');
    assert.match(research, /await ssr\.measure\('user-context', \(\) => userContext\)/);
});


test('watchlist does not wait for the slowest extended quote', () => {
    // Contrato reforzado: la cotización extendida (línea decorativa) ya no se
    // espera NI con presupuesto en el render de servidor — cada carga en frío
    // pagaba el tope de 700 ms. La pide el cliente tras el primer pintado.
    assert.doesNotMatch(watchlist, /getExtendedQuote/);
    assert.doesNotMatch(watchlist, /EXTENDED_QUOTE_BUDGET_MS/);
    const client = readFileSync('components/common/ExtendedHoursLine.tsx', 'utf8');
    // 31-oct-2026: la línea sigue pidiéndose en cliente tras el primer
    // pintado, pero las filas de una página viajan en UNA acción batch
    // (medido en prod: 12 POSTs de acción por carga -> 1 por ventana).
    assert.match(client, /batchedSymbol\('extended-quote'/);
    assert.match(client, /fetchExtendedQuotes\(symbols\)/);
});
