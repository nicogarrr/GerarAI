/**
 * La sección Colecciones de /knowledge pintaba las 10 colecciones por
 * defecto vacías con el mismo peso que las que tienen documentos (11
 * tarjetas, 10 de ruido, cada una con su botón Eliminar) antes de la tabla
 * de documentos. Ahora: las colecciones con documentos van primero y las
 * vacías quedan plegadas en un <details>, conservando su borrado.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/knowledge-empty-collections-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');

describe('knowledge empty collections guard', () => {
  it('separa colecciones con documentos de las vacías', () => {
    assert.match(page, /collectionsWithCount\.nonEmpty/);
    assert.match(page, /collectionsWithCount\.empty/);
  });

  it('las vacías quedan plegadas en un desplegable etiquetado', () => {
    assert.match(page, /<details className="mt-3">/);
    assert.match(page, /knowledge\.emptyCollections\.other/);
    assert.match(page, /knowledge\.emptyCollections\.one/);
    const esK = JSON.parse(readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8'));
    assert.match(esK.emptyCollections.other, /colecciones vacías/);
    assert.match(esK.emptyCollections.one, /colección vacía/);
  });

  it('las vacías conservan su botón de borrado dentro del desplegable', () => {
    const details = page.match(/<details className="mt-3">[\s\S]*?<\/details>/);
    // La cifra principal de colecciones solo cuenta las que tienen
    // documentos; las vacías no compiten con lo útil.
    assert.match(page, /value: collectionsWithCount\.nonEmpty\.length/);
    assert.match(page, /min-h-12 cursor-pointer items-center break-words/);
    assert.ok(details, 'desplegable localizado');
    assert.match(details[0], /<DeleteCollectionButton collectionId=\{collection\.id\} name=\{collection\.name\} \/>/);
  });

  it('la lista principal ya no repite "en esta vista" ni muestra vacías', () => {
    assert.ok(!page.includes('documentos en esta vista'), 'copy "en esta vista" eliminado');
  });

  it('el conteo de vacías se dice una sola vez, en el desplegable', () => {
    // Antes salía también como pie de la cifra Colecciones y, sin ninguna
    // con documentos, «Ninguna colección tiene documentos todavía» encima
    // del desplegable: tres veces el mismo vacío en una pantalla.
    assert.equal(page.match(/knowledge\.emptyCollections\.(one|other)/g)?.length, 2);
    assert.ok(!page.includes('knowledge.noCollectionsWithDocs'), 'sin frase vacía redundante');
    const cached = readFileSync('components/knowledge/KnowledgeCachedView.tsx', 'utf8');
    assert.ok(!cached.includes('knowledge.noCollectionsWithDocs'), 'vista guardada sin frase redundante');
  });
});

describe('knowledge index progress and empty collection actions guard', () => {
  it('el progreso buscable se ve sin abrir el detalle técnico', () => {
    const button = readFileSync('components/knowledge/LibraryIndexBackfillButton.tsx', 'utf8');
    assert.match(button, /role="progressbar"/);
    assert.match(button, /aria-valuenow=\{pct\}/);
    assert.match(button, /knowledge\.indexSearchableProgress/);
    // La página pasa los totales reales; sin ellos la barra mentiría.
    assert.match(page, /indexedChunks=\{library\.indexTotals\.indexed_chunks\}/);
    assert.match(page, /totalChunks=\{library\.indexTotals\.chunks\}/);
    assert.match(page, /pendingChunks=\{library\.indexTotals\.pending_chunks\}/);
    const esK = JSON.parse(readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8'));
    assert.match(esK.indexSearchableProgress, /% buscable/);
  });

  it('cada colección vacía ofrece añadir un documento a esa colección', () => {
    const details = page.match(/<details className="mt-3">[\s\S]*?<\/details>/);
    assert.ok(details, 'desplegable localizado');
    assert.match(details[0], /knowledge\.emptyCollectionsHint/);
    assert.match(details[0], /\/knowledge\?tab=subir&collection=\$\{collection\.id\}/);
    assert.match(details[0], /knowledge\.addDocumentToCollection/);
    // La pestaña Subir preselecciona solo una colección del tenant.
    assert.match(page, /collections\.some\(\(collection\) => String\(collection\.id\) === query\.collection\)/);
    assert.match(page, /name="collection_id" defaultValue=\{uploadCollectionId\}/);
  });

  it('sin bloque grande de «no tengo datos» en Biblioteca', () => {
    assert.ok(!/no tengo datos/i.test(page), 'copy de callejón sin salida eliminado');
    const esK = readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8');
    assert.ok(!/no tengo datos/i.test(esK), 'sin «no tengo datos» en el diccionario');
  });
});

describe('knowledge stale document param guard', () => {
  it('los fragmentos solo se piden si el documento existe en la biblioteca', () => {
    const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
    assert.match(page, /await getKnowledgeDocument\(selectedDocumentId\)/);
    assert.match(page, /if \(selectedExists\) \{[\s\S]*?getKnowledgeDocumentChunks\(selectedDocument!\.id\)/);
    assert.ok(!page.includes('Promise.all([getKnowledgeLibrary(), getKnowledgeDocumentChunks(selectedDocumentId)])'), 'ya no se piden fragmentos a ciegas en paralelo');
  });
});
