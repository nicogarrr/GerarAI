/** Auditoría visual 2026-12-12: /propicks abría con «ProPicks IA» y la
 * metodología colapsada; en 5 s un usuario nuevo no sabía qué era ni que
 * no es una recomendación de compra. Subtítulo llano siempre visible. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

test('ProPicks explica en llano qué es antes de las pestañas', () => {
    const page = readFileSync('app/(root)/propicks/page.tsx', 'utf8');
    assert.match(page, /propicks\.page\.subtitle/);
    assert.ok(page.indexOf('propicks.page.subtitle') < page.indexOf('<ProPicksTabs'));
    for (const loc of ['es', 'en']) {
        const messages = JSON.parse(readFileSync(`lib/i18n/messages/${loc}/propicks.json`, 'utf8'));
        assert.ok(messages.page.subtitle.length > 40, `${loc} subtitle`);
    }
});
