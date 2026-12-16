/**
 * Jerga visible por nivel (auditoría principiante 2026-12-15): en Simple
 * la navegación se llama por lo que hace cada destino, sin siglas ni
 * anglicismos; Intermedio/Experto conservan el nombre técnico. Este
 * guard fija que las etiquetas llanas no reintroduzcan jerga y que las
 * cinco superficies de navegación pasen por plainLabelKey.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const navEs = JSON.parse(readFileSync('lib/i18n/messages/es/nav.json', 'utf8'));
const navEn = JSON.parse(readFileSync('lib/i18n/messages/en/nav.json', 'utf8'));

const JARGON = /\b(watchlist|insider|13f|dca|propicks|what-if|screener|backtest|ranking|ytd|fomc|filings?|amplitud|mediana|volatilidad|futuros|cotizaci[oó]n|breadth|median|volatility|futures)\b/i;

test('las etiquetas y descripciones llanas no contienen jerga (es y en)', () => {
    for (const nav of [navEs, navEn]) {
        for (const section of ['itemsPlain', 'descriptionsPlain']) {
            assert.ok(nav[section], `falta ${section}`);
            for (const [key, value] of Object.entries(nav[section])) {
                assert.ok(!JARGON.test(String(value)), `${section}.${key} reintroduce jerga: ${value}`);
            }
        }
    }
    assert.equal(navEs.itemsPlain.inteligencia, 'Cómo va tu cartera');
    assert.equal(navEs.itemsPlain.cuellos, 'Lo que escasea');
    assert.equal(navEs.itemsPlain.watchlist, 'Empresas que sigo');
    assert.equal(navEs.itemsPlain.insider, 'Compras de directivos');
    assert.equal(navEs.itemsPlain.ownership, 'Grandes fondos');
    // El nombre técnico sigue existiendo para Intermedio/Experto.
    assert.equal(navEs.items.watchlist, 'Watchlist');
    assert.equal(navEs.items.ownership, '13F');
});

test('toda superficie de navegación etiqueta según el nivel', () => {
    for (const file of [
        'components/NavItems.tsx',
        'components/layout/Sidebar.tsx',
        'components/layout/BottomNav.tsx',
        'components/layout/HubChildren.tsx',
        'components/SearchCommandDialog.tsx',
    ]) {
        assert.match(readFileSync(file, 'utf8'), /plainLabelKey\(/, `${file} no usa plainLabelKey`);
    }
    // El buscador sigue encontrando el destino por su nombre técnico.
    const dialog = readFileSync('components/SearchCommandDialog.tsx', 'utf8');
    assert.match(dialog, /exactHaystacks: \[t\(item\.labelKey\)/);
});

test('toda descripción de destino del catálogo tiene versión llana (es y en)', () => {
    // Las tarjetas de hub (HubChildren) y el buscador enseñan la
    // descripción de cada destino: si una no tiene versión llana, en
    // Simple se explica con la técnica (amplitud, mediana, futuros…).
    const constants = readFileSync('lib/constants.ts', 'utf8');
    const described = new Set(
        [...constants.matchAll(/descriptionKey: 'nav\.descriptions\.(\w+)'/g)].map((m) => m[1]),
    );
    assert.ok(described.size >= 10, 'catálogo sin descripciones: el guard no mide nada');
    for (const nav of [navEs, navEn]) {
        for (const key of described) {
            assert.ok(nav.descriptions[key], `falta descriptions.${key}`);
            assert.ok(nav.descriptionsPlain[key], `falta descriptionsPlain.${key}: en Simple se vería la técnica`);
        }
    }
    // Y el mapa de nivel las usa todas, no solo existen en i18n.
    const mode = readFileSync('lib/ui/experience-mode.ts', 'utf8');
    for (const key of described) {
        assert.ok(
            mode.includes(`'nav.descriptions.${key}': 'nav.descriptionsPlain.${key}'`),
            `plainDescriptionKey no mapea nav.descriptions.${key}`,
        );
    }
});
