import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { groupLetters, type LetterDoc } from '../app/(root)/inversores/cartas/letters.ts';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { pulsoHoy } from '../lib/market/pulso-hoy.ts';

const read = (p: string) => readFileSync(p, 'utf8');
const doc = (id: number, title: string, author: string | null, extra: Partial<LetterDoc> = {}): LetterDoc => ({
    id, title, author, document_type: 'fund_letter',
    source_url: null, publication_date: null, status: 'ready', ...extra,
});

// Auditoría 9fb0e4cc: conteos que no cuadran en ProPicks, Resúmenes,
// Cartas y Biblioteca. Cada cifra anunciada tiene que reconciliar con
// las que se enseñan al lado.

test('cartas: Howard Marks no sale dos veces y la suma de autores es el total', () => {
    const groups = groupLetters([
        doc(1, 'Oaktree memo: Sea Change 2022', 'Howard Marks', { publication_date: '2022-12-13' }),
        // La misma carta, guardada bajo la variante del fondo y sin fecha:
        // antes contaba dos veces y creaba un segundo autor.
        doc(2, 'Oaktree memo: Sea Change 2022', 'Oaktree Capital'),
        doc(3, 'Oaktree memo: The Illusion of Knowledge 2022', 'Howard Marks (Oaktree)'),
        doc(4, 'Berkshire Hathaway - Carta anual accionistas 2023', 'Warren Buffett'),
    ]);
    const marks = groups.filter((g) => g.name === 'Howard Marks');
    assert.equal(marks.length, 1, 'un solo grupo Howard Marks');
    assert.deepEqual(marks[0].letters.map((l) => l.id).sort(), [1, 3], 'sin la copia duplicada');
    assert.ok(marks[0].aliases.includes('Howard Marks (Oaktree)'), 'las variantes guardadas se conservan para el chat');
    const total = groups.reduce((sum, g) => sum + g.letters.length, 0);
    assert.equal(total, 3, 'la suma de autores es el total tras deduplicar');
});

test('cartas: la cabecera anuncia el total y el autor elegido lleva su cuenta', () => {
    const page = read('app/(root)/inversores/cartas/page.tsx');
    // Forma vigente: la cuenta pasa por el formateador count() y el
    // singular tiene su clave («1 carta», no «1 cartas»).
    assert.match(page, /countTotalOne', \{ count: count\(totalLetters\) \}/);
    assert.match(page, /countTotal', \{ count: count\(totalLetters\) \}/);
    assert.match(page, /countOne', \{ count: count\(selected\.letters\.length\) \}/);
    assert.match(page, /authorName\(selected\.name\)\} · \{selected\.letters\.length === 1/);
    assert.ok(!page.includes("letters.authors')} · {t('investors.letters.count'"), 'el total ya no es la cuenta del seleccionado');
});

test('resúmenes: suben + bajan + sin cambio = medidos (16 + 22 + 1 = 39)', () => {
    type Quote = NonNullable<Parameters<typeof pulsoHoy>[0][number]>;
    const quote = (symbol: string, changePercent: number): Quote => ({
        symbol, nameKey: 'gspc', kind: 'indice', unit: 'index', decimals: 2,
        price: 100, change: changePercent, changePercent, timestamp: 1,
        currency: null, session: 'regular', exchangeName: null, instrumentType: null,
    });
    const quotes = [
        ...Array.from({ length: 16 }, (_, i) => quote(`U${i}`, 0.5)),
        ...Array.from({ length: 22 }, (_, i) => quote(`D${i}`, -0.5)),
        quote('F0', 0.001),
    ];
    const pulso = pulsoHoy(quotes);
    assert.equal(pulso.suben + pulso.bajan + pulso.planos, pulso.medidos);
    assert.deepEqual([pulso.suben, pulso.bajan, pulso.planos, pulso.medidos], [16, 22, 1, 39]);
    const page = read('app/(root)/resumenes/page.tsx');
    assert.match(page, /markets\.hoy\.planos/);
    assert.match(page, /markets\.hoy\.medidos/);
});

test('propicks: el corte Top N se explica contra la cantidad pedida', () => {
    const content = read('components/proPicks/EnhancedProPicksContent.tsx');
    assert.match(content, /picks\.length < appliedFilters\.limit/);
    assert.match(content, /propicks\.content\.cutBelowLimit/);
    assert.match(content, /propicks\.content\.cutAtLimit/);
    assert.match(content, /propicks\.content\.passedBeforeFilters/);
});

test('biblioteca: pendientes con denominador y afectados sin doble conteo', () => {
    const page = read('app/(root)/knowledge/page.tsx');
    for (const param of ['indexed:', 'chunks:', 'pending:', 'affected:', 'totalDocuments:']) {
        assert.ok(page.includes(param), `indexPendingBody recibe ${param}`);
    }
    assert.match(page, /documents_not_fully_searchable \+ library\.indexTotals\.documents_without_text/);
});

test('biblioteca: colecciones y documentos reconcilian contra el total', () => {
    // Auditoría 2026-12-17: 56 frente a 57 colecciones (la cifra cuenta
    // solo las que tienen documentos) y 2.211 frente a 2.212 documentos
    // (la suma por colección deja fuera los sin colección). El pie de la
    // cifra y la fila «Sin colección» cierran ambas sumas, también en la
    // copia guardada, y los contadores se formatean como la cifra
    // principal (2.211, no 2211).
    for (const file of ['app/(root)/knowledge/page.tsx', 'components/knowledge/KnowledgeCachedView.tsx']) {
        const page = read(file);
        assert.match(page, /unassignedDocuments = .*scope === 'shared' \? 0 : Math\.max\(/, `${file}: sin colección solo en biblioteca propia`);
        assert.match(page, /collectionsCaptionOne/, `${file}: pie que reconcilia colecciones`);
        assert.match(page, /knowledge\.noCollection/, `${file}: fila sin colección`);
        assert.match(page, /documentsCount\.other', \{ count: formatNumber\((count|collection\.count)/, `${file}: contador formateado`);
    }
});

test('i18n: las claves nuevas existen en es y en con los mismos huecos', () => {
    const get = (locale: string, area: string, path: string) =>
        path.split('.').reduce((node: any, key) => node?.[key], JSON.parse(read(`lib/i18n/messages/${locale}/${area}.json`)));
    const holes = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    const keys: Array<[string, string]> = [
        ['markets', 'hoy.planos'], ['markets', 'hoy.medidos'],
        ['propicks', 'content.cutBelowLimit'], ['propicks', 'content.cutAtLimit'],
        ['propicks', 'content.passedBeforeFilters'],
        ['investors', 'letters.countTotal'], ['knowledge', 'indexPendingBody'],
        ['investors', 'letters.countOne'], ['investors', 'letters.countTotalOne'],
        ['knowledge', 'stats.collectionsCaptionOne'], ['knowledge', 'stats.collectionsCaptionOther'],
    ];
    for (const [area, path] of keys) {
        const es = get('es', area, path);
        const en = get('en', area, path);
        assert.equal(typeof es, 'string', `${area}.${path} en es`);
        assert.equal(typeof en, 'string', `${area}.${path} en en`);
        assert.deepEqual(holes(en), holes(es), `${area}.${path}: mismos huecos`);
    }
});
