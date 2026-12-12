import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const page = readFileSync('app/(root)/knowledge/page.tsx', 'utf8');
const pager = readFileSync('components/knowledge/LibraryPagination.tsx', 'utf8');

test('documentos de la Biblioteca: paginador arriba y abajo', () => {
  // Documentos paginan con LibraryPagination (20, numerado) en los dos extremos.
  assert.equal((page.match(/<LibraryPagination offset=\{documentOffset\}/g) ?? []).length, 2);
});

test('principios: paginador arriba y abajo', () => {
  assert.equal((page.match(/<PageNavigation[^>]*parameter="principleOffset"/g) ?? []).length, 2);
});

test('el tamano de pagina es una sola constante por lista y no hay 50 sueltos en el paginador', () => {
  assert.match(page, /const KNOWLEDGE_PAGE_SIZE = LIBRARY_PAGE_SIZE;/);
  assert.match(page, /const PRINCIPLE_PAGE_SIZE = 50;/);
  const nav = page.slice(page.indexOf('function PageNavigation'));
  assert.doesNotMatch(nav, /pageSize=\{50\}/);
  assert.match(nav, /pageSize=\{PRINCIPLE_PAGE_SIZE\}/);
});

test('una sola pagina no pinta paginador', () => {
  assert.match(pager, /if \(total <= pageSize && offset === 0\) return null;/);
});
