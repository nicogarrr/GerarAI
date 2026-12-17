/**
 * Guard del panel «Últimas noticias» de la ficha (QA 18/10): fechas es-ES,
 * dedupe por el titular mostrado y cero relleno de «traducción no
 * disponible» bajo titulares en inglés.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const headline = readFileSync('components/research/NewsHeadline.tsx', 'utf8');
const flow = readFileSync('components/research/NewsEventsFlow.tsx', 'utf8');

test('el archivo conserva fecha localizada y procedencia de la fecha', () => {
    assert.match(flow, /formatUserDate\(day, undefined, undefined, locale\)/);
    assert.ok(flow.includes("date_source === 'ingested_at_fallback'"));
    assert.ok(flow.includes("date_source === 'gdelt_first_seen'"));
});

test('el archivo ordena cronológicamente y deduplica el tramo mostrado', () => {
    // Misma composición que la portada: sin ordenar, la ficha pintaba
    // fechas que subían y bajaban (materialidad del backend).
    assert.ok(page.includes('orderedDedupedNewsEvents(fetchedNews.slice(0, NEWS_PAGE_SIZE))'));
});

test('sin relleno de traducción bajo el titular', () => {
    assert.ok(!headline.includes('traducción no disponible'), 'nada de meta-texto de fallo: el original ya es honesto');
    // La traducción, cuando existe, sigue etiquetada con su provenance.
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/researchShared.json', 'utf8')).translate;
    assert.ok(headline.includes("{t('researchShared.translate.autoLabel')}"));
    assert.equal(es.autoLabel, 'Traducción automática · español');
    // Forma vigente: summary táctil de 48px.
    assert.ok(headline.includes("<summary className=\"flex min-h-12 cursor-pointer items-center py-2 text-base\">{t('researchShared.translate.viewOriginal')}</summary>"), 'misma etiqueta que el resumen: una sola «Ver original» por fila');
    assert.equal(es.viewOriginal, 'Ver original');
    assert.ok(!headline.includes('Ver titular original'), 'sin doble etiqueta «Ver titular original»/«Ver original» (Tester 4 nº4)');
});
