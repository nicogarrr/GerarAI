import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
test('overview independent reads launch before workspace/market waits and builders', () => {
    const identity = page.indexOf('const company = snapshot.company');
    // Acepta la espera directa o envuelta en ssr.measure('view', ...) (solo observabilidad).
    const barrier = page.search(/const \[watchlist, viewSettled\] = await (?:ssr\.measure\('view', \(\) => )?Promise\.all/);
    assert.ok(barrier > -1, 'barrera watchlist/view encontrada');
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
    assert.match(page, /node: <DeferredResearchSection build=\{build\} onError=\{onError\}/);
    assert.match(page, /MobileCollapse deferMount[^\n]+DeferredAnalystHistory/);
    assert.match(page, /MobileCollapse deferMount[^\n]+DeferredAnalystTargets symbol=/);
    assert.doesNotMatch(page, /DeferredAnalystTargets initial=\{overviewAnalystsPromise\}/);
    assert.match(page, /getAnalystConsensus\(quoteSymbolFor/);
    assert.match(page, /<MobileCollapse title=\{t\('research.fichaDcaSignalsTitle'\)\}><Suspense fallback=\{null\}><DcaHitRatesSection ticker=\{ticker\} \/><\/Suspense><\/MobileCollapse>/);
});
