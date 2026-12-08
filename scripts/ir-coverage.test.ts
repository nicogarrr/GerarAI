/**
 * Cobertura del registro IR: clasificacion pura sobre un registro sintetico.
 * Ejecucion: node --experimental-strip-types --test scripts/ir-coverage.test.ts
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import { irCoverage, parseArgs, parseTickers } from './ir-coverage.mjs';

const REG = {
    AAA: { verifiedOn: '2026-12-01', events: [] },
    BBB: { verifiedOn: '2026-10-01', events: [] },
    'IBE.MC': { verifiedOn: '2026-11-30', events: [] },
    CCC: { verifiedOn: 'ayer', events: [] },
    DDD: { verifiedOn: '2027-01-01', events: [] },
    'XX.L.MC': { verifiedOn: '2026-12-01', events: [] },
    ZZA: { verifiedOn: '2026-12-01', events: [] },
};

test('clasifica cubiertos, sin registro, alias BME e invalidos; dedup y mayusculas', () => {
    const r = irCoverage(REG, ['aaa', 'AAA', ' bbb ', 'ZZZ', 'IBE', 'a b', '', 'EEE.MC', 'CCC'], '2026-12-08');
    assert.equal(r.solicitados, 6);
    assert.deepEqual(r.sin_registro, ['EEE.MC', 'ZZZ']);
    assert.deepEqual(r.posible_alias_bme, ['IBE']);
    assert.deepEqual(r.invalidos, ['a b', '']);
    assert.equal(r.cubiertos, 3);
    assert.equal(r.cobertura_pct, 50);
});

test('el alias BME no cuenta como cubierto y un ticker con punto no se aliasa', () => {
    const r = irCoverage(REG, ['IBE', 'IBE.MC', 'FOO.L'], '2026-12-08');
    assert.deepEqual(r.posible_alias_bme, ['IBE']);
    assert.equal(r.cubiertos, 1);
    assert.deepEqual(r.sin_registro, ['FOO.L']);
});

test('un ticker con punto no se aliasa aunque exista <ticker>.MC en el registro', () => {
    const r = irCoverage(REG, ['XX.L'], '2026-12-08');
    assert.deepEqual(r.posible_alias_bme, []);
    assert.deepEqual(r.sin_registro, ['XX.L']);
});

test('porcentaje con un decimal y empates de antiguedad por ticker', () => {
    const r = irCoverage(REG, ['ZZA', 'AAA', 'N1', 'N2'], '2026-12-08');
    assert.equal(r.cobertura_pct, 50);
    assert.equal(irCoverage(REG, ['AAA', 'N1', 'N2'], '2026-12-08').cobertura_pct, 33.3);
    assert.deepEqual(r.antiguedad.map((a: { ticker: string }) => a.ticker), ['AAA', 'ZZA']);
    assert.deepEqual(irCoverage(REG, ['ZZA', 'AAA'], '2026-12-08').antiguedad.map((a: { ticker: string }) => a.ticker), ['AAA', 'ZZA']);
});

test('sin tickers: N/D, nunca 0 %', () => {
    const r = irCoverage(REG, [], '2026-12-08');
    assert.equal(r.solicitados, 0);
    assert.equal(r.cobertura_pct, 'N/D');
});

test('antiguedad: dias, umbral exclusivo, fecha ilegible o futura = N/D', () => {
    const r = irCoverage(REG, ['AAA', 'BBB', 'CCC', 'DDD'], '2026-12-08', 38);
    const by = Object.fromEntries(r.antiguedad.map((a: { ticker: string }) => [a.ticker, a]));
    assert.deepEqual(by.AAA, { ticker: 'AAA', verifiedOn: '2026-12-01', dias: 7, vieja: false });
    assert.deepEqual(by.BBB, { ticker: 'BBB', verifiedOn: '2026-10-01', dias: 68, vieja: true });
    assert.deepEqual(by.CCC, { ticker: 'CCC', verifiedOn: null, dias: null, vieja: null });
    assert.deepEqual(by.DDD, { ticker: 'DDD', verifiedOn: '2027-01-01', dias: null, vieja: null });
    assert.equal(r.verificacion_vieja, 1);
    assert.equal(r.verificacion_sin_dato, 2);
    // frontera: exactamente staleDays dias NO es vieja
    assert.equal(irCoverage(REG, ['AAA'], '2026-12-08', 7).antiguedad[0].vieja, false);
    assert.equal(irCoverage(REG, ['AAA'], '2026-12-08', 6).antiguedad[0].vieja, true);
});

test('orden: mas antiguas primero, N/D al final', () => {
    const r = irCoverage(REG, ['AAA', 'BBB', 'CCC'], '2026-12-08');
    assert.deepEqual(r.antiguedad.map((a: { ticker: string }) => a.ticker), ['BBB', 'AAA', 'CCC']);
});

test('entradas invalidas lanzan en vez de adivinar', () => {
    assert.throws(() => irCoverage(REG, ['AAA'], 'hoy'));
    assert.throws(() => irCoverage(REG, ['AAA'], '2026-02-31'));
    assert.throws(() => irCoverage(REG, ['AAA'], '2026-12-08', -1));
    assert.throws(() => irCoverage(REG, ['AAA'], '2026-12-08', 1.5));
    assert.throws(() => irCoverage(REG, ['AAA'], '2026-12-08', Number('x')));
});

test('claves heredadas de Object no cuentan como registro', () => {
    const r = irCoverage(REG, ['constructor', 'toString'], '2026-12-08');
    assert.equal(r.cubiertos, 0);
    assert.deepEqual(r.sin_registro, ['CONSTRUCTOR', 'TOSTRING']);
});

test('parseTickers: comas, saltos de linea, comentarios y vacios', () => {
    assert.deepEqual(parseTickers('a,b\n# c,d\n e \n\n,f'), ['a', 'b', 'e', 'f']);
});

test('parseArgs: acumula, valida y rechaza lo desconocido', () => {
    assert.deepEqual(parseArgs(['--tickers', 'A,B', '--tickers', 'C', '--today', '2026-12-08', '--stale-days', '10', '--file', 'x']),
        { tickers: ['A', 'B', 'C'], file: 'x', today: '2026-12-08', staleDays: 10 });
    assert.throws(() => parseArgs(['--nope']));
    assert.throws(() => parseArgs(['--tickers']));
});

test('sobre el registro real: cada clave del registro solicitada queda cubierta', async () => {
    // @ts-expect-error TS5097: la extension explicita la exige node --experimental-strip-types.
    const { IR_REGISTRY } = await import('../lib/ir-registry.ts');
    const keys = Object.keys(IR_REGISTRY);
    const r = irCoverage(IR_REGISTRY, keys, '2026-12-08');
    assert.equal(r.cubiertos, keys.length);
    assert.equal(r.cobertura_pct, 100);
    assert.deepEqual(r.sin_registro, []);
});

test('forma del ticker: 12 caracteres validos, 13 no; "." y "-" si, "_" y espacios no; empieza por letra o digito', () => {
    const r = irCoverage(REG, ['ABCDEFGHIJKL', 'ABCDEFGHIJKLM', 'BRK-B', 'BRK.B', 'A_B', 'A B', '-AB', '.AB', 'A$B'], '2026-12-08');
    assert.deepEqual(r.sin_registro, ['ABCDEFGHIJKL', 'BRK-B', 'BRK.B']);
    assert.deepEqual(r.invalidos, ['ABCDEFGHIJKLM', 'A_B', 'A B', '-AB', '.AB', 'A$B']);
    assert.equal(r.solicitados, 3);
});
