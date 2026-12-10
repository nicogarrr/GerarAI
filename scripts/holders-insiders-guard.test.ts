// Guard: la pantalla de propietarios combina 13F e insiders Form 4 (SEC,
// gratis), siempre con degradacion honesta y enlaces solo a fuente real.
import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const insidersSection = readFileSync('components/research/InsidersSection.tsx', 'utf8');

test('holders view incluye panel insiders Form 4 via endpoint persistido', () => {
    // #7304: la ficha usa getInsiderSummary -> InsidersSection (insidersV2).
    assert.match(page, /getInsiderSummary\(ticker\)/);
    assert.match(page, /<InsidersSection/);
    assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).insidersV2.title, 'Insiders (Form 4 y 5)');
    assert.match(page, /insider\.actions/);
});

test('enlaces insider solo con URL SEC verificada (safeHttpUrl)', () => {
    assert.match(insidersSection, /safeHttpUrl\(row\.source_url\)/);
    assert.doesNotMatch(insidersSection, /href=\{row\.source_url\}/);
});

test('sin operaciones persistidas -> EmptyState honesto, nunca lista vacia inventada', () => {
    assert.match(insidersSection, /research\.insidersV2\.empty/);
    const empty = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).insidersV2.empty;
    assert.match(empty, /^Sin operaciones de insiders guardadas/);
});
