/**
 * Guard de duplicados visuales (queja de Nicolás 13-dic-2026, tras #8464):
 * la misma cifra o el mismo aviso no sale dos veces en una pantalla con
 * bases distintas sin rotular.
 * Ejecución: node --experimental-strip-types --test scripts/duplicados-visuales-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const glance = readFileSync('components/research/QuickGlancePanel.tsx', 'utf8');
const esResearch = readFileSync('lib/i18n/messages/es/research.json', 'utf8');
const enResearch = readFileSync('lib/i18n/messages/en/research.json', 'utf8');
const watchlistPage = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
const esWatchlist = readFileSync('lib/i18n/messages/es/watchlist.json', 'utf8');
const enWatchlist = readFileSync('lib/i18n/messages/en/watchlist.json', 'utf8');
const notice = readFileSync('components/ai/AiAvailabilityNotice.tsx', 'utf8');
const brainPanel = readFileSync('components/brain/GlobalBrainPanel.tsx', 'utf8');

test('el recorrido del Vistazo rotula su precio base (ASTS: dos % sin base)', () => {
    assert.match(glance, /meanUpside', \{ pct: formatPercent\(recorrido[\s\S]*?price: formatPrice\(livePrice, analystTarget\.currency\)/);
    assert.match(esResearch, /"meanUpside": "Recorrido a la media: \{pct\} vs \{price\}"/);
    assert.match(enResearch, /"meanUpside": "Upside to mean: \{pct\} vs \{price\}"/);
});

test('la procedencia de la watchlist se dice una vez, en la barra, no en el resumen de puesto', () => {
    assert.doesNotMatch(esWatchlist, /"summary": "[^"]*\{source\}/);
    assert.doesNotMatch(enWatchlist, /"summary": "[^"]*\{source\}/);
    assert.doesNotMatch(watchlistPage, /fairValue\.summary', \{ source:/);
    // La nota de la barra sigue llevando la procedencia (tesis/motor).
    assert.match(watchlistPage, /overview\.sourceNote', \{ labels: breakdown\.labels\.join\(' \/ '\), source: sourceNote \}/);
});

test('el aviso de disponibilidad de IA idéntico se pinta una sola vez por pantalla', () => {
    assert.match(notice, /useNoticeSlot\(/);
    assert.match(notice, /if \(!noticeVisible\) return null;/);
    // El panel flotante del Cerebro gana sobre el aviso de la página.
    assert.match(brainPanel, /<AiAvailabilityNotice availability=\{availability\} dedupePriority=\{1\} \/>/);
});
