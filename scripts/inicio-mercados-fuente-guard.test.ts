// Guard: Inicio y Mercados declaran la misma fuente visible (Yahoo Finance)
// junto a la hora de corte, la fila de decisión no llama «crítica» a una
// alerta sin titular ni fuente y «Tu cartera hoy» no pinta rejilla vacía.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const strip = readFileSync('components/market/HomeMarketStrip.tsx', 'utf8');
const grid = readFileSync('components/market/MarketSnapshotGrid.tsx', 'utf8');
const overview = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
const marketsEs = readFileSync('lib/i18n/messages/es/markets.json', 'utf8');
const marketsEn = readFileSync('lib/i18n/messages/en/markets.json', 'utf8');
const homeEs = readFileSync('lib/i18n/messages/es/home.json', 'utf8');
const homeEn = readFileSync('lib/i18n/messages/en/home.json', 'utf8');

test('Inicio muestra la fuente visible, no solo dentro de la (i)', () => {
    // Inicio y Explorar delegan la atribución en la misma rejilla. La
    // cabecera no debe repetirla; el test de render comprueba el texto visible.
    assert.match(strip, /<MarketSnapshotGrid\b/);
    assert.doesNotMatch(strip, /home\.market\.source'/);
    assert.ok(grid.includes("t('home.market.sourceCut'"));
    assert.ok(grid.includes("t('home.market.source')"));
    for (const dictionary of [homeEs, homeEn]) {
        assert.match(JSON.parse(dictionary).market.sourceCut, /Yahoo Finance.*\{time\}.*Madrid/);
    }
    assert.ok(homeEs.includes('"source": "Fuente: Yahoo Finance"'));
    assert.ok(homeEn.includes('"source": "Source: Yahoo Finance"'));
});

test('Mercados declara fuente junto a la hora de actualización', () => {
    assert.ok(marketsEs.includes('(hora de Madrid) · Yahoo Finance'));
    assert.ok(marketsEn.includes('(Madrid time) · Yahoo Finance'));
});

test('la fila de decisión no promueve una noticia respaldada solo por un enlace', () => {
    assert.match(overview, /needsHeadlineReview\(item\)/);
    assert.match(overview, /actionable: !reviewNote/);
    assert.match(overview, /row\.actionable !== false/);
    assert.match(overview, /alerts\.triggered\.openEventSource/);
});

test('Tu cartera hoy no pinta la rejilla de posiciones vacía', () => {
    assert.ok(overview.includes('sortedHoldings.length > 0 ? ('));
});
