import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const button = readFileSync('components/research/ThesisGenerateButton.tsx', 'utf8');
const fetchLatest = readFileSync('lib/research/thesis-jobs-fetch.ts', 'utf8');
const latestRoute = readFileSync('app/api/companies/[ticker]/thesis-jobs/latest/route.ts', 'utf8');
const scheduler = readFileSync('data-engine/app/workers/scheduler.py', 'utf8');
const route = readFileSync('data-engine/app/api/routes/thesis.py', 'utf8');

// Waiver F359 RETIRADO el 12-dic-2026 (A18): la premisa del waiver del
// 10-dic era falsa. 8e525a893 no quitó el wiring de recuperación de #935:
// cambió la lectura de montaje de server action (getLatestThesisJob) a
// route handler GET en paralelo (fetchLatestThesisJob ->
// /api/companies/[ticker]/thesis-jobs/latest -> getLatestThesisJob), y el
// botón conserva remount/focus/visibilitychange, el candado anti-doble-
// arranque y la guarda de desmontaje. El pin solo quedó desactualizado
// (buscaba el nombre viejo); se actualiza al wiring real y se fija la
// cadena completa para que un corte en cualquier eslabón rompa el guard.
test('F359: remount/focus recovers the server job, never starts it again', () => {
    assert.match(button, /await fetchLatestThesisJob\(ticker\)/);
    assert.match(button, /addEventListener\('visibilitychange', onVisible\)/);
    assert.match(button, /addEventListener\('focus', recover\)/);
    assert.match(button, /\['queued', 'running', 'retrying', 'dispatch_failed'\]/);
    assert.match(button, /if \(busy \|\| startingRef\.current\) return/);
    assert.match(button, /if \(disposed\) return/);
    assert.doesNotMatch(button, /localStorage|sessionStorage/);
    // La cadena de recuperación, eslabón a eslabón: fetch -> route -> action.
    assert.match(fetchLatest, /\/api\/companies\/\$\{encodeURIComponent\(ticker\)\}\/thesis-jobs\/latest/);
    assert.match(latestRoute, /getLatestThesisJob\(ticker\)/);
});

test('F359: dispatch recovery runs server-side, enqueue does no enrichment', () => {
    assert.match(scheduler, /_register\(scheduler, reconcile_thesis_dispatches, "interval",\s*job_id="thesis_dispatch_recovery", minutes=1\)/);
    const enqueue = route.slice(route.indexOf('def generate_thesis_async'), route.indexOf('@router.get("/jobs/{run_id}", response_model=ThesisJobStatusOut)'));
    assert.doesNotMatch(enqueue, /ensure_company_stub/);
    assert.match(route, /@router.get\("\/jobs", response_model=ThesisLatestJobOut\)/);
});
