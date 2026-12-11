/**
 * Quick win UX 6: /research ordenado por relevancia
 * (tesis > cartera > watchlist > resto).
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { researchRelevanceKey, sortCompaniesByRelevance } from '../lib/research/relevance.ts';

const page = readFileSync('app/(root)/research/page.tsx', 'utf8');
const actions = readFileSync('lib/actions/research.actions.ts', 'utf8');

test('los buckets de relevancia son tesis > cartera > watchlist > resto', () => {
    const portfolio = new Set(['COST']);
    const watchlist = new Set(['NFLX']);
    assert.equal(researchRelevanceKey('AAPL', true, portfolio, watchlist), 0);
    assert.equal(researchRelevanceKey('COST', true, portfolio, watchlist), 0, 'la tesis gana a la cartera');
    assert.equal(researchRelevanceKey('cost', false, portfolio, watchlist), 1, 'normalización');
    assert.equal(researchRelevanceKey('NFLX', false, portfolio, watchlist), 2);
    assert.equal(researchRelevanceKey('AAPL', false, portfolio, watchlist), 3);
});

test('el orden es estable: bucket y luego ticker', () => {
    const companies = [{ ticker: 'ZZZ' }, { ticker: 'AAA' }, { ticker: 'MID' }, { ticker: 'TESIS' }];
    const ordered = sortCompaniesByRelevance(
        companies,
        (company) => company.ticker === 'TESIS',
        new Set(['ZZZ']),
        new Set(['MID']),
    );
    assert.deepEqual(ordered.map((company) => company.ticker), ['TESIS', 'ZZZ', 'MID', 'AAA']);
    assert.deepEqual(companies.map((company) => company.ticker), ['ZZZ', 'AAA', 'MID', 'TESIS'], 'no muta la entrada');
});

test('la página degrada sin fabricar pertenencia ni tesis', () => {
    // Lectura de tesis fallida (null): el bucket queda vacío y el recuento de
    // «Valorables» se declara N/D, nunca afirma tesis inexistentes.
    assert.match(page, /thesisTickers === null \? null : new Set\(thesisTickers\.map\(normalizeTicker\)\)/);
    assert.match(page, /thesisSet\?\.has\(ticker\) \?\? false/);
    // Lecturas de contexto degradan a vacío, no a badges/orden fabricados.
    // allSettled distingue «vacío» de «no se pudo leer» para los contadores.
    assert.match(page, /Promise\.allSettled\(\[/);
    assert.match(page, /getResearchPortfolioPositions\(\),/);
    assert.match(page, /getWatchlistState\(\),/);
    assert.match(page, /portfolioResult\.status === 'fulfilled'/);
    // Solo posiciones abiertas cuentan como cartera (misma semántica que los badges).
    assert.match(readFileSync('lib/research/portfolio-membership.ts', 'utf8'), /row\.quantity !== 0/);
});

test('el bucket tesis sale de UNA query DISTINCT, no de un snapshot por empresa', () => {
    // Endpoint ligero del backend (misma semántica que latest_thesis del
    // snapshot) consumido por el dashboard; la página NO ordena mirando
    // snapshots de todas las empresas.
    assert.match(actions, /\/api\/companies\/thesis-tickers/);
    assert.doesNotMatch(page, /latest_thesis != null/);
    assert.match(page, /sortCompaniesByRelevance\(/);
});

test('los snapshots van en lotes acotados y un lote fallido se aísla', () => {
    assert.match(page, /SNAPSHOT_BATCH_SIZE = 50/);
    // La clasificación de «Valorables» solo pide snapshots de empresas con
    // tesis; la página visible solo pide los completos que no vinieron de ahí.
    // El fallback se limita a los fallos visibles, no repite el lote.
    assert.ok(
        page.indexOf('paginateResearchIndex(sorted') < page.indexOf('loadSnapshots(snapshotsToRead)'),
        'los snapshots visibles se piden tras paginar',
    );
    assert.match(page, /readSnapshotBatches\(unique, SNAPSHOT_BATCH_SIZE, fetchInBatches, getResearchCompanySnapshots, normalizeTicker\)/);
    assert.match(page, /readSnapshotBatches\(unique, SNAPSHOT_BATCH_SIZE, fetchInBatches, getResearchCompanySnapshotsLean, normalizeTicker\)/);
    assert.match(page, /if \(!visiblePressure && visible\.unreadable\.size\)/);
    assert.match(page, /const runClassification[\s\S]*?visiblePressure[\s\S]*?Promise\.resolve/);
    assert.equal((page.match(/loadSnapshots\(snapshotsToRead\)/g) ?? []).length, 1);
    assert.doesNotMatch(page, /snapshots-visible-retry|loadSnapshots\(\[\.\.\.visible\.unreadable\]/);
    assert.match(page, /recoverVisibleSnapshots\(\s*visible, sliceTickers, readVisibleSnapshotFallback/);
    assert.match(page, /visible\.unreadable\.size > 0[\s\S]*research\.visibleSnapshotsPartial/);
    // El lote caído marca sus tarjetas como no leídas, nunca fabrica snapshots
    // (mergeSnapshotBatches, extraido a lib/research/load-snapshots.ts).
    const loadSnapshots = readFileSync('lib/research/load-snapshots.ts', 'utf8');
    assert.match(loadSnapshots, /part === null/);
    assert.match(loadSnapshots, /mergeSnapshotBatches\(tickers, batchSize, batches, normalize\)/);
    assert.match(loadSnapshots, /unreadable\.add\(ticker\)/);
});
