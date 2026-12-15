// Guard: el calendario va entre Alertas y Watchlist en Inicio, y la Watchlist
// declara su criterio de orden (las últimas añadidas) cuando recorta la lista.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const PAGE = readFileSync('app/(root)/inicio/page.tsx', 'utf8');
const OVERVIEW = readFileSync('components/PersonalizedOverview.tsx', 'utf8');

test('la página pasa el calendario como afterAlerts y no lo pinta al final', () => {
    assert.ok(PAGE.includes('afterAlerts='));
    // Las noticias (<PortfolioNews>, que pinta <NewsSection>) van al final.
    assert.ok(PAGE.indexOf('<EarningsDayStrip />') < PAGE.indexOf('<PortfolioNews'));
    assert.ok(!/\/>\s*<Suspense fallback=\{null\}>\s*<EarningsDayStrip/.test(PAGE));
});

test('el calendario llega al layout del inicio como bloque propio', () => {
    // Contrato vigente: el orden del inicio es configurable (Personalizar;
    // DEFAULT_HOME_LAYOUT y presets en lib/home/home-layout.ts). Lo fijo es
    // el cableado: afterAlerts alimenta el bloque calendar y el layout lo
    // pinta via parseHomeLayout.
    assert.ok(OVERVIEW.includes('calendar: afterAlerts'), 'el bloque calendar se alimenta de afterAlerts');
    assert.ok(OVERVIEW.includes('parseHomeLayout'), 'el orden viene del layout configurable');
    assert.ok(OVERVIEW.includes('blocks[block]'), 'los bloques se pintan según el layout');
    const layout = readFileSync('lib/home/home-layout.ts', 'utf8');
    assert.ok(layout.includes('DEFAULT_HOME_LAYOUT'), 'existe el layout por defecto');
});

test('la watchlist indica que muestra las últimas añadidas', () => {
    assert.ok(OVERVIEW.includes('home.watchlist.lastNOfTotal'));
    const dict = JSON.parse(readFileSync('lib/i18n/messages/es/home.json', 'utf8'));
    assert.ok(dict.watchlist.lastNOfTotal.includes('últimas añadidas de'), dict.watchlist.lastNOfTotal);
});
