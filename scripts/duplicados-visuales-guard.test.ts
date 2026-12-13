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

test('el aviso del Cerebro no repite su texto dentro de la misma línea (bug 01:49)', () => {
    const esBrain = readFileSync('lib/i18n/messages/es/brain.json', 'utf8');
    const enBrain = readFileSync('lib/i18n/messages/en/brain.json', 'utf8');
    // Degradado en una frase y renovación sin repetir «cuota agotada».
    assert.match(esBrain, /"degraded": "IA limitada: se usará un respaldo y la respuesta puede quedar incompleta\."/);
    assert.match(esBrain, /"resetsAt": "La cuota se renueva el \{date\}\."/);
    assert.match(enBrain, /"degraded": "AI is limited: a backup will be used and the answer may be incomplete\."/);
    assert.match(enBrain, /"resetsAt": "The quota renews on \{date\}\."/);
    // El motivo que ya dice el estado no se concatena otra vez.
    assert.match(notice, /const redundantReason = \(key === 'degraded' && status\?\.reason === 'fallback'\)/);
    assert.match(notice, /\(key === 'off' && status\?\.reason === 'disabled'\)/);
    // Sin ruido de hora de comprobación y renovación en la misma línea.
    assert.doesNotMatch(notice, /aiAvailability\.(checkedAt|checkFailedAt)/);
    assert.match(notice, /\{renewalCopy \? ` \$\{renewalCopy\}` : null\}<\/p>/);
});

test('el aviso de filas futuras de Insider sale una sola vez en la pagina', () => {
    const insiderPage = readFileSync('app/(root)/insider/page.tsx', 'utf8');
    const insiderFeed = readFileSync('components/insider/InsiderFeed.tsx', 'utf8');
    const insiderOps = readFileSync('components/insider/InsiderOperationsView.tsx', 'utf8');
    // Una sola linea bajo la cabecera, con el mayor conteo (no la suma).
    assert.match(insiderPage, /Math\.max\(operations\?\.excluded_future_rows \?\? 0, feed\?\.excluded_future_rows \?\? 0\)/);
    assert.match(insiderPage, /insider\.operations\.excludedFutureRows/);
    // Ni el feed ni el agregado lo repiten por seccion.
    assert.doesNotMatch(insiderFeed, /excludedFutureRows/);
    assert.doesNotMatch(insiderOps, /excludedFutureRows/);
});

test('Insider por ticker no duplica Senales y Filings en la vista principal', () => {
    const signalsView = readFileSync('components/insider/InsiderSignalsView.tsx', 'utf8');
    // Con senales visibles el detalle de filings va plegado a un toque;
    // sin senales se abre porque es lo unico que hay que ensenar.
    assert.match(signalsView, /<details open=\{signals\.length === 0\}>/);
});
