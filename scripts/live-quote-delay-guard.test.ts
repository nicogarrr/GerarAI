/**
 * Guard del estado de frescura por fila (lib/market/live-quote-delay.ts,
 * 14-dic-2026, carril frescura/intradía):
 *
 * - La clase de retraso PUBLICADA por Yahoo solo existe para las plazas de
 *   acciones con clase verificada (15 min en .MC/.PA/.DE/.AS, 20 en .L/.MI);
 *   nórdicas, índices, futuros, materias y divisas devuelven null (sin clase
 *   publicada: desconocida, nunca tiempo real implícito).
 * - El estado por fila compara la edad OBSERVADA con la clase publicada y
 *   nunca infiere "cierre": otro día => 'earlier-date' (último dato
 *   disponible); mismo día y edad mayor que la clase (+ holgura) =>
 *   'older-than-published' (causa desconocida).
 * - Las claves i18n nuevas no prometen tiempo real (misma política que el
 *   guard de notas: UNMEASURED).
 *
 * Ejecución: node --experimental-strip-types --test scripts/live-quote-delay-guard.test.ts
 */
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
// @ts-expect-error -- node --test (--experimental-strip-types) exige la extension .ts
import { publishedDelayMinutes, liveRowDelayState, PUBLISHED_DELAY_GRACE_MINUTES } from '../lib/market/live-quote-delay.ts';
// @ts-expect-error -- node --test (--experimental-strip-types) exige la extension .ts
import { LIVE_QUOTE_GROUPS } from '../lib/market/live-quotes.ts';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const es = JSON.parse(readFileSync(join(root, 'lib/i18n/messages/es/markets.json'), 'utf8'));
const en = JSON.parse(readFileSync(join(root, 'lib/i18n/messages/en/markets.json'), 'utf8'));

const spec = (symbol: string, kind: 'indice' | 'futuro' | 'accion' | 'materia' | 'divisa') =>
    ({ symbol, kind }) as { symbol: string; kind: 'indice' | 'futuro' | 'accion' | 'materia' | 'divisa' };

test('clase publicada solo para plazas de acciones verificadas', () => {
    for (const [symbol, expected] of [['SAN.MC', 15], ['MC.PA', 15], ['SAP.DE', 15], ['ASML.AS', 15], ['SHEL.L', 20], ['ENI.MI', 20]] as const) {
        assert.equal(publishedDelayMinutes(spec(symbol, 'accion')), expected, symbol);
    }
    // Nórdicas: Yahoo publica dato inmediato (0) en Nasdaq OMX; no es una
    // garantía de tiempo real, la hora de la fila manda.
    for (const symbol of ['NOKIA.HE', 'ERIC-B.ST', 'NOVO-B.CO']) {
        assert.equal(publishedDelayMinutes(spec(symbol, 'accion')), 0, symbol);
    }
    // Ningún grupo no-acción tiene clase publicada verificada.
    for (const symbol of ['^GSPC', '^FTSE', '^N225', 'ES=F', 'GC=F', 'EURUSD=X']) {
        for (const kind of ['indice', 'futuro', 'materia', 'divisa'] as const) {
            assert.equal(publishedDelayMinutes(spec(symbol, kind)), null, `${symbol} ${kind}`);
        }
    }
});

test('todo símbolo del catálogo de acciones tiene clase 15/20 o nórdica null', () => {
    const acciones = LIVE_QUOTE_GROUPS.find((g) => g.key === 'accion');
    assert.ok(acciones, 'grupo accion ausente del catálogo');
    for (const s of acciones.specs) {
        const published = publishedDelayMinutes(s);
        assert.ok(published === 15 || published === 20 || published === 0 || published === null, `${s.symbol}: clase inesperada ${published}`);
    }
    for (const g of LIVE_QUOTE_GROUPS.filter((x) => x.key !== 'accion')) {
        for (const s of g.specs) {
            assert.equal(publishedDelayMinutes(s), null, `${s.symbol}: clase publicada sin verificar`);
        }
    }
});

test('estado por fila: nunca infiere cierre ni tiempo real', () => {
    const san = spec('SAN.MC', 'accion');
    // Sin cotización o sin hora válida: frescura desconocida.
    assert.equal(liveRowDelayState(san, { hasQuote: false, timed: false, ageSeconds: null, sameDay: false }), 'no-quote');
    assert.equal(liveRowDelayState(san, { hasQuote: true, timed: false, ageSeconds: null, sameDay: false }), 'no-time');
    // Otro día: último dato disponible (la etiqueta visible es "Dato del {día}").
    assert.equal(liveRowDelayState(san, { hasQuote: true, timed: true, ageSeconds: 55_800, sameDay: false }), 'earlier-date');
    // Dentro de la clase publicada (15 min + holgura): sin etiqueta extra.
    assert.equal(liveRowDelayState(san, { hasQuote: true, timed: true, ageSeconds: 15 * 60 + 43, sameDay: true }), 'within-published');
    assert.equal(liveRowDelayState(san, { hasQuote: true, timed: true, ageSeconds: (15 + PUBLISHED_DELAY_GRACE_MINUTES) * 60, sameDay: true }), 'within-published');
    // Más antigua que la clase publicada: causa desconocida (p.ej. DOM.MC 22m43s el 11-dic).
    assert.equal(liveRowDelayState(san, { hasQuote: true, timed: true, ageSeconds: 22 * 60 + 43, sameDay: true }), 'older-than-published');
    assert.equal(liveRowDelayState(spec('SHEL.L', 'accion'), { hasQuote: true, timed: true, ageSeconds: 21 * 60, sameDay: true }), 'within-published');
    assert.equal(liveRowDelayState(spec('SHEL.L', 'accion'), { hasQuote: true, timed: true, ageSeconds: 24 * 60, sameDay: true }), 'older-than-published');
    // Nórdica con clase publicada inmediata (0): 60 s entra en la holgura;
    // 10 min ya es más antiguo que lo publicado, causa desconocida.
    assert.equal(liveRowDelayState(spec('NOKIA.HE', 'accion'), { hasQuote: true, timed: true, ageSeconds: 60, sameDay: true }), 'within-published');
    assert.equal(liveRowDelayState(spec('NOKIA.HE', 'accion'), { hasQuote: true, timed: true, ageSeconds: 10 * 60, sameDay: true }), 'older-than-published');
    // Sin clase publicada (índices, divisas): desconocida, nunca tiempo real.
    assert.equal(liveRowDelayState(spec('EURUSD=X', 'divisa'), { hasQuote: true, timed: true, ageSeconds: 5, sameDay: true }), 'class-unknown');
});

test('las etiquetas nuevas existen en es/en y no prometen tiempo real', () => {
    const UNMEASURED_ES = /tiempo real|en directo|hora real/i;
    const UNMEASURED_EN = /real[- ]time|\blive\b/i;
    for (const key of ['olderThanPublished', 'delayUnpublished', 'expectedMinutes', 'expectedImmediate'] as const) {
        assert.ok(typeof es.live[key] === 'string' && typeof en.live[key] === 'string', `clave ausente: ${key}`);
        assert.doesNotMatch(es.live[key], UNMEASURED_ES, `es.${key}`);
        assert.doesNotMatch(en.live[key], UNMEASURED_EN, `en.${key}`);
    }
    // La etiqueta visible habla solo de edad (nunca de cierre ni de tiempo
    // real); la clase esperada va en el detalle accesible.
    assert.match(es.live.olderThanPublished as string, /^Más antiguo de lo esperado$/);
    assert.match(en.live.olderThanPublished as string, /^Older than expected$/);
    assert.match(es.live.delayUnpublished as string, /^Retraso no publicado$/);
    assert.doesNotMatch(es.live.olderThanPublished as string, /cierre|clase/i);
    assert.doesNotMatch(en.live.olderThanPublished as string, /close|class/i);
    // La nota de acciones atribuye a Yahoo la clase de cada plaza, con la
    // hora de la fila como referencia.
    assert.match(es.live.notes.accion as string, /Yahoo publica dato inmediato y la hora de cada fila es la referencia/);
    assert.match(en.live.notes.accion as string, /Yahoo publishes immediate data and the row timestamp is the reference/);
});
