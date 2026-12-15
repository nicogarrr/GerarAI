import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

test('la búsqueda por texto conserva los filtros de Biblioteca', () => {
  const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
  const actions = readFileSync('lib/actions/research-tools.actions.ts', 'utf8');
  assert.match(page, /searchResearchLibrary\(\{ query: searchQuery, docType, docLang \}\)/);
  assert.match(actions, /document_types: csv\(KNOWLEDGE_TYPE_FILTERS\[input\.docType \?\? ''\]\)/);
  assert.match(actions, /document_language: input\.docLang === 'es' \|\| input\.docLang === 'en' \? input\.docLang : null/);
});
