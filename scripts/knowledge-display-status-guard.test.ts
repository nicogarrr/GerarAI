/**
 * Estado honesto de la Biblioteca (auditoría 2026-12-14): un documento con
 * 0 de 998 fragmentos buscables figuraba «lista», y los 3.194 fragmentos
 * pendientes / 2 documentos sin texto no se veían en ningún total. La
 * insignia pinta `display_status` del backend y la página muestra el
 * agregado de toda la biblioteca.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/knowledge-display-status-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
const cached = readFileSync('components/knowledge/KnowledgeCachedView.tsx', 'utf8');
const actions = readFileSync('lib/actions/research-tools.actions.ts', 'utf8');

describe('knowledge display status guard', () => {
  it('la insignia usa display_status, no el status persistido', () => {
    assert.match(page, /label\(document\.display_status \?\? document\.status, t\)/);
    assert.match(cached, /label\(document\.display_status \?\? document\.status, t\)/);
    for (const key of ['no_text', 'not_searchable', 'partially_searchable', 'index_unknown']) {
      assert.ok(page.includes(key), `page etiqueta ${key}`);
      assert.ok(cached.includes(key), `cache etiqueta ${key}`);
    }
  });

  it('el total de pendientes de toda la biblioteca se pinta', () => {
    assert.match(actions, /indexTotals: documentPage\.index_totals \?\? null/);
    assert.match(page, /library\.indexTotals\.pending_chunks/);
    assert.match(page, /library\.indexTotals\.documents_without_text/);
    assert.match(page, /knowledge\.indexPendingTitle/);
  });

  it('copy es/en de los estados honestos', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/knowledge.json', 'utf8'));
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/knowledge.json', 'utf8'));
    assert.equal(es.status.notSearchable, 'no buscable');
    assert.equal(es.status.noText, 'sin texto');
    assert.equal(en.status.notSearchable, 'not searchable');
    assert.match(es.indexPendingBody, /\{pending\}/);
    assert.match(en.indexPendingBody, /\{pending\}/);
  });
});
