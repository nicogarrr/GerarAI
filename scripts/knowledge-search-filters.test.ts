import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

test('la búsqueda por texto conserva los filtros de Biblioteca', () => {
  const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
  const actions = readFileSync('lib/actions/research-tools.actions.ts', 'utf8');
  assert.match(page, /searchResearchLibrary\(\{\s*query: searchQuery, docType, docLang,\s*entityTypes: 'knowledge_chunk', statuses: 'ready',\s*\}\)/);
  assert.match(actions, /document_types: csv\(KNOWLEDGE_TYPE_FILTERS\[input\.docType \?\? ''\]\)/);
  assert.match(actions, /document_language: input\.docLang === 'es' \|\| input\.docLang === 'en' \? input\.docLang : null/);
  // La degradación tras timeout híbrido conserva los mismos filtros:
  // solo cambia include_vector/page_size entre intentos.
  assert.match(actions, /attempt\(true, 30, 25_000\)/);
  assert.match(actions, /attempt\(false, 20, 15_000\)/);
});
