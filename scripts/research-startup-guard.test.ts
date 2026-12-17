import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
test('overview independent reads launch before workspace/market waits and builders', () => {
    const identity = page.indexOf('const company = snapshot.company');
    const barrier = page.indexOf("const viewSettled = await ssr.measure('view', () => viewPromise)");
    assert.ok(barrier > -1, 'solo se espera el workspace de entrada');
    const membership = page.indexOf("const membership = withResearchTelemetry('watchlist'");
    assert.ok(membership > -1 && membership < barrier, 'el seguimiento se pide en paralelo');
    assert.doesNotMatch(page, /await membership|Promise\.all\(\[[^\]]*membership/);
    assert.match(page, /<FollowButtonSlot[^>]*membership=\{membership\}/);
    for (const name of ['overviewOwnershipPromise', 'overviewHoldingPromise', 'overviewAnalystsPromise', 'overviewKeyStatsPromise']) {
        const launch = page.indexOf(`const ${name}`);
        assert.ok(launch > identity && launch < barrier, name);
        assert.match(page.slice(launch, barrier), /activeView === 'overview'/);
    }
    // El PER canonico necesita la cotizacion: se lanza tras la barrera, solo en overview.
    assert.match(page, /const overviewCanonicalPerPromise = activeView === 'overview'/);
});
test('overview and optional sections stream, while DCA mounting stays untouched', () => {
    assert.match(page, /optionalSection\('resumen', t\('research\.fichaSecResumen'\), buildOverviewContent\)/);
    assert.doesNotMatch(page, /node: await buildOverviewContent/);
    // Valoración igual: diferida con esqueleto, nunca esperada al construir
    // la página (navegar a ?view=valoracion dejaba la ficha sin esqueleto).
    assert.match(page, /optionalSection\('valoracion', t\('research\.fichaSecValoracion'\), buildValuationContent\)/);
    assert.doesNotMatch(page, /node: await buildValuationContent/);
    assert.match(page, /node: <DeferredResearchSection build=\{build\} onError=\{onError\}/);
    assert.match(page, /MobileCollapse deferMount[^\n]+DeferredAnalystHistory/);
    assert.match(page, /MobileCollapse deferMount[^\n]+DeferredAnalystTargets symbol=/);
    const factory = page.slice(page.indexOf('const optionalSection ='), page.indexOf('let sections: TabSection[];'));
    assert.ok(factory.length > 0);
    assert.doesNotMatch(factory, /\bbuild\s*\(/, 'la fábrica no ejecuta el builder al construir la ficha');
    assert.doesNotMatch(page, /await build(?:Overview|Valuation)Content\(/);
    // Solo Resumen anticipa el consenso para su superficie superior. El
    // panel comparte esa promesa, y cuando no existe conserva la carga al montar.
    assert.match(page, /const overviewAnalystsPromise = activeView === 'overview'\s*\? getAnalystConsensus[^\n]* : undefined;/);
    assert.match(page, /<DeferredAnalystTargets[^>]*initial=\{overviewAnalystsPromise\}/);
    const panels = readFileSync('components/research/DeferredAnalystPanels.tsx', 'utf8');
    assert.match(panels, /usePanel\(symbol, readAnalystTargets, initial\)/);
    assert.match(panels, /Promise\.resolve\(initial \?\? read\(symbol\)\)/);
    assert.match(page, /getAnalystConsensus\(quoteSymbolFor/);
    assert.match(page, /<MobileCollapse title=\{t\('research.fichaDcaSignalsTitle'\)\}><Suspense fallback=\{null\}><DcaHitRatesSection ticker=\{ticker\} \/><\/Suspense><\/MobileCollapse>/);
});
