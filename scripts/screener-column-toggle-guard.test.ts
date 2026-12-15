import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

// B4: el conmutador de columnas del screener solo funciona si las tres piezas
// estan cableadas: el page envuelve la tabla con ColumnToggle y etiqueta cada
// th/td con data-col, y globals.css tiene la regla estatica de cada clave
// (Tailwind no genera clases interpoladas; una clave sin regla no se ocultaria
// nunca y el checkbox mentiria).

test('B4: el screener envuelve su tabla con ColumnToggle y declara las 4 columnas conmutable', () => {
    const page = readFileSync('app/(root)/screener/page.tsx', 'utf8');
    assert.ok(page.includes("import ColumnToggle from '@/components/tables/ColumnToggle';"), 'falta el import');
    assert.ok(page.includes('tableId="screener"'), 'la tabla no esta envuelta con tableId="screener"');
    for (const key of ['name', 'price', 'change', 'mktcap']) {
        assert.ok(page.includes(`key: '${key}'`), `falta la columna ${key} en las props de ColumnToggle`);
    }
});

test('B4: cada th y td del screener lleva su data-col', () => {
    const page = readFileSync('app/(root)/screener/page.tsx', 'utf8');
    // Las columnas ordenables pintan su th via sortHeader (data-col={dataCol}
    // en el helper + la llamada con la clave); el resto, th literal.
    assert.ok(page.includes('data-col={dataCol}'), 'el helper sortHeader etiqueta su th');
    for (const key of ['ticker', 'name', 'price', 'change', 'mktcap', 'follow']) {
        const thLiteral = page.includes(`<th data-col="${key}"`);
        const thViaHelper = new RegExp(`sortHeader\\('[^']+', '${key}'`).test(page);
        assert.ok(thLiteral || thViaHelper, `falta <th data-col="${key}"> (literal o via sortHeader)`);
        assert.ok(page.includes(`<td data-col="${key}"`), `falta <td data-col="${key}">`);
    }
});

test('B4: globals.css tiene regla estatica para cada clave conmutable del screener', () => {
    const css = readFileSync('app/globals.css', 'utf8');
    for (const key of ['name', 'price', 'change', 'mktcap']) {
        assert.ok(
            css.includes(`[data-coltoggle="screener"][data-hidden~="${key}"] [data-col="${key}"]`),
            `falta la regla CSS de la columna ${key}`,
        );
    }
});

test('B4: los textos del conmutador existen en es y en', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/ui.json', 'utf8'));
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/ui.json', 'utf8'));
    assert.equal(es.colToggle.button, 'Columnas');
    assert.equal(es.colToggle.reset, 'Restablecer');
    assert.ok(en.colToggle.button.length > 0 && en.colToggle.reset.length > 0, 'faltan textos en');
});

test('B4: las claves conmutables del page coinciden con las reglas CSS (sin huerfanas)', () => {
    const page = readFileSync('app/(root)/screener/page.tsx', 'utf8');
    const css = readFileSync('app/globals.css', 'utf8');
    const propKeys = [...page.matchAll(/key: '([a-z]+)'/g)].map((m) => m[1]);
    const cssKeys = [...css.matchAll(/\[data-coltoggle="screener"\]\[data-hidden~="([a-z]+)"\]/g)].map((m) => m[1]);
    assert.deepEqual([...propKeys].sort(), [...cssKeys].sort());
});

test('la capitalización prometida en el resumen nace visible también en móvil', () => {
    // plainSummary promete «cuánto vale la empresa entera (capitalización)»:
    // sin priority, ColumnToggle la ocultaba por defecto en <md y la
    // columna no aparecía (auditoría 15-dic-2026).
    const page = readFileSync('app/(root)/screener/page.tsx', 'utf8');
    assert.match(page, /key: 'mktcap'[^}]*priority: true/);
});
