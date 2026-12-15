/**
 * Guard de las notas de retraso del panel /mercados (lib/i18n/messages/*).
 *
 * Política vigente (3-dic-2026, item QA «jerga de medición interna en
 * /mercados», copy aprobado por Nico vía Main): cada nota de grupo dice su
 * CLASE de retraso en lenguaje de usuario («unos 15 minutos de retraso»),
 * SIN fechas de medición, segundos entre muestras ni marco de «muestra
 * medida»: eso es jerga interna del QA. La cifra de cada grupo tiene que
 * casar con lo medido para esa fuente (herramienta interna:
 * scripts/verify-live-markets.mjs); si un grupo no tiene medida propia, la
 * nota usa la forma genérica sin cifra.
 *
 * Esto REVIERTE la política del 18-nov-2026 (muestra medida y fechada),
 * que defendía que el retraso del feed gratuito cambia sin aviso y toda
 * cifra debía ir fechada. Riesgo aceptado al aprobar el nuevo copy: una
 * clase de retraso sin fecha puede quedar obsoleta si Yahoo cambia el feed;
 * la red de seguridad es re-medir con verify-live-markets.mjs.
 *
 * Reglas:
 * - Cada nota de grupo (es y en) afirma una clase de retraso («retraso» /
 *   «delayed») acorde con lo medido para ese grupo.
 * - Ninguna nota lleva jerga de medición: «medido/a», «muestra», fecha de
 *   medición, segundos entre muestras (603-609), «measured», «sample».
 * - Ninguna nota, caption ni título afirma «tiempo real», «en directo» o
 *   «live»: la frescura la dice la hora y la antigüedad de cada fila.
 *
 * Ejecución: node --experimental-strip-types --test scripts/live-markets-delay-notes-guard.test.ts
 */
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
// @ts-expect-error -- node --test (--experimental-strip-types) exige la extension .ts
// en runtime; tsc la prohibe (TS5097). El supresor vive solo en este test.
import { LIVE_QUOTE_GROUPS } from '../lib/market/live-quotes.ts';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const es = JSON.parse(readFileSync(join(root, 'lib/i18n/messages/es/markets.json'), 'utf8'));
const en = JSON.parse(readFileSync(join(root, 'lib/i18n/messages/en/markets.json'), 'utf8'));

const GROUPS = ['indice', 'futuro', 'accion', 'materia', 'divisa'] as const;
const DATE_ES = /\b\d{1,2}-[a-z]{3}-\d{4}\b/;
const DATE_EN = /\b[A-Z][a-z]{2} \d{1,2}, \d{4}\b/;
// «muestra en» es el verbo (se muestra en Mercados), no la muestra medida.
const JARGON_ES = /\bmedid[ao]\b|\bmedición\b|\bmuestra\b(?!\s+en\b)|603-609/i;
const JARGON_EN = /\bmeasured\b|\bmeasurement\b|\bsample\b|603-609/i;
const UNMEASURED_ES = /tiempo real|en directo|hora real/i;
const UNMEASURED_EN = /real[- ]time|\blive\b/i;
// Clase de retraso medida por grupo (verify-live-markets.mjs, 18-nov-2026):
// la nota tiene que declarar la cifra de SU grupo, ni más ni menos.
const DELAY_CLASS: Record<(typeof GROUPS)[number], { es: RegExp; en: RegExp }> = {
    indice: { es: /15 minutos de retraso/, en: /15 minutes delayed/ },
    futuro: { es: /10 minutos de retraso/, en: /10 minutes delayed/ },
    // Clases NOMINALES publicadas por Yahoo: 15 min para .MC/.PA/.DE/.AS y
    // 20 min para .L/.MI. La nota las presenta como estimaciones publicadas,
    // no como lo medido: la referencia que manda es la hora de cada fila
    // (medido 2026-12-11: LSE/^FTSE/.MI llegaban ~15 min en sesion).
    accion: {
        es: /según las estimaciones publicadas por Yahoo: unos 15 minutos en España, París, Xetra y Ámsterdam, y unos 20 minutos en Londres y Milán/,
        en: /according to Yahoo's published estimates: about 15 minutes in Spain, Paris, Xetra and Amsterdam, and about 20 minutes in London and Milan/,
    },
    materia: { es: /10 minutos de retraso/, en: /10 minutes delayed/ },
    divisa: { es: /sin retraso apreciable/, en: /no appreciable delay/ },
};

test('los grupos del guard de notas son exactamente los del catalogo', () => {
    // Si el catalogo gana un grupo nuevo (p.ej. cripto), este guard debe
    // fallar hasta que el grupo tenga nota y clase de retraso medida: un
    // array GROUPS desactualizado dejaria el grupo nuevo sin nota exigida.
    const catalogKeys = LIVE_QUOTE_GROUPS.map((g) => g.key).sort();
    const guardKeys = [...GROUPS].sort();
    assert.deepEqual(guardKeys, catalogKeys, `grupos desincronizados: guard=${guardKeys} catalogo=${catalogKeys}`);
    for (const key of catalogKeys) {
        assert.ok(typeof es.live.notes[key] === 'string' && typeof en.live.notes[key] === 'string', `nota ausente para el grupo ${key} del catalogo`);
    }
});

test('cada nota de grupo declara la clase de retraso medida para SU grupo (es y en)', () => {
    for (const key of GROUPS) {
        const noteEs = es.live.notes[key] as string;
        const noteEn = en.live.notes[key] as string;
        assert.ok(noteEs && noteEn, `nota ausente para ${key}`);
        assert.match(noteEs, DELAY_CLASS[key].es, `nota es de ${key} no declara su clase: ${noteEs}`);
        assert.match(noteEn, DELAY_CLASS[key].en, `nota en de ${key} no declara su clase: ${noteEn}`);
    }
});

test('la nota de acciones remite a la hora de la fila sin prometer una demora uniforme', () => {
    assert.match(es.live.notes.accion as string, /Consulta la hora de cada cotización/);
    assert.match(en.live.notes.accion as string, /Check the timestamp on each quote/);
    assert.doesNotMatch(es.live.notes.accion as string, /Llegan con unos 15 minutos de retraso/);
    assert.doesNotMatch(en.live.notes.accion as string, /They arrive about 15 minutes delayed/);
});

test('ninguna nota lleva jerga de medición (fecha, muestra, segundos)', () => {
    for (const key of GROUPS) {
        const noteEs = es.live.notes[key] as string;
        const noteEn = en.live.notes[key] as string;
        assert.doesNotMatch(noteEs, JARGON_ES, `nota es de ${key}: ${noteEs}`);
        assert.doesNotMatch(noteEs, DATE_ES, `nota es de ${key} con fecha de medición: ${noteEs}`);
        assert.doesNotMatch(noteEn, JARGON_EN, `nota en de ${key}: ${noteEn}`);
        assert.doesNotMatch(noteEn, DATE_EN, `nota en de ${key} con fecha de medición: ${noteEn}`);
    }
});

test('la nota de índices distingue lo inmediato de lo retrasado (veracidad por fila)', () => {
    for (const notes of [es.live.notes, en.live.notes]) {
        const note = notes.indice as string;
        assert.match(note, /S&P 500/, 'la nota de índices nombra qué va sin retraso apreciable');
        assert.match(note, /VIX/, 'la nota de índices nombra qué va retrasado');
    }
    // Clase Asia medida 10-dic-2026 (madrugada CET, mercados abiertos):
    // ~15-20 min. La nota debe nombrarla: con ella en el catalogo, decir
    // solo "pueden llegar con retraso" esconderia una cifra ya medida.
    assert.match(es.live.notes.indice as string, /asiáticos llegan con unos 15-20 minutos de retraso/, 'nota es de índices sin la clase Asia medida');
    assert.match(en.live.notes.indice as string, /Asian indices arrive about 15-20 minutes delayed/, 'nota en de índices sin la clase Asia medida');
});

test('ninguna superficie del panel afirma frescura genérica sin medir', () => {
    for (const key of GROUPS) {
        assert.doesNotMatch(es.live.notes[key] as string, UNMEASURED_ES, `nota es de ${key}`);
        assert.doesNotMatch(en.live.notes[key] as string, UNMEASURED_EN, `nota en de ${key}`);
    }
    for (const surface of ['tableCaption', 'pageDescription', 'metaDescription'] as const) {
        assert.doesNotMatch(es.live[surface] ?? es[surface] ?? '', UNMEASURED_ES, `es ${surface}`);
        assert.doesNotMatch(en.live[surface] ?? en[surface] ?? '', UNMEASURED_EN, `en ${surface}`);
    }
});


test('los títulos de pestaña (live.tabs) son exactamente los grupos del catalogo, es y en', () => {
    // Una pestaña sin grupo pinta vacia; un grupo sin título sale sin
    // nombre. Las claves tienen que casar en los dos idiomas (10-dic-2026:
    // la pestaña de acciones paso a "Acciones Europa" sin tocar claves).
    for (const lang of [es, en]) {
        assert.ok(lang.live.tabs && typeof lang.live.tabs === 'object', 'live.tabs ausente');
        const tabKeys = Object.keys(lang.live.tabs).sort();
        const catalogKeys = LIVE_QUOTE_GROUPS.map((g) => g.key).sort();
        assert.deepEqual(tabKeys, catalogKeys, `tabs desincronizadas: tabs=${tabKeys} catalogo=${catalogKeys}`);
        for (const key of catalogKeys) {
            const title = lang.live.tabs[key] as string;
            assert.ok(typeof title === 'string' && title.trim().length > 0, `título vacío para ${key}`);
        }
    }
});
