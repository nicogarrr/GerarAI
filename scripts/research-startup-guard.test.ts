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
    assert.match(page, /node: <DeferredResearchSection build=\{buildOverviewContent\}/);
    assert.doesNotMatch(page, /node: await buildOverviewContent/);
    // Valoración igual: diferida con esqueleto, nunca esperada al construir
    // la página (navegar a ?view=valoracion dejaba la ficha sin esqueleto).
    assert.match(page, /node: <DeferredResearchSection build=\{buildValuationContent\}/);
    assert.doesNotMatch(page, /node: await buildValuationContent/);
    assert.match(page, /node: <DeferredResearchSection build=\{build\} onError=\{onError\}/);
    assert.match(page, /MobileCollapse deferMount[^\n]+DeferredAnalystHistory/);
    assert.match(page, /MobileCollapse deferMount[^\n]+DeferredAnalystTargets symbol=/);
    assert.doesNotMatch(page, /DeferredAnalystTargets initial=\{overviewAnalystsPromise\}/);
    assert.match(page, /getAnalystConsensus\(quoteSymbolFor/);
    assert.match(page, /<MobileCollapse title=\{t\('research.fichaDcaSignalsTitle'\)\}><Suspense fallback=\{null\}><DcaHitRatesSection ticker=\{ticker\} \/><\/Suspense><\/MobileCollapse>/);
});
