// Guard: Inicio no repite el rendimiento en una tarjeta de prosa aparte; el
// titular MWRR/XIRR (misma cifra que Cartera) y el enlace "Ver qué ha cambiado en X" se mantienen.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const SRC = readFileSync('components/PersonalizedOverview.tsx', 'utf8');

test('no hay tarjeta "Tu cartera en una línea"', () => {
    assert.ok(!SRC.includes('Tu cartera en una línea'));
});

test('se conserva el enlace al cambio de la posición top y el titular MWRR/XIRR', () => {
    assert.ok(SRC.includes('home.portfolio.reviewMover'));
    const dict = JSON.parse(readFileSync('lib/i18n/messages/es/home.json', 'utf8'));
    assert.equal(dict.portfolio.reviewMover, 'Revisar {symbol} (mayor variación desde la compra)');
    assert.ok(SRC.includes('portfolio.summary.headlineReturnTitle'));
    assert.ok(SRC.includes('home-gain-on-cost'));
});
