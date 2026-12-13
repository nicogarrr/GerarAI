import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

// El menú móvil sustituyó a la antigua barra de Inversores. Los destinos
// de Descubrir, también los secundarios, deben conservar los 44 px.
test('el botón y los destinos del menú móvil tienen un objetivo táctil de 44px', () => {
  const trigger = readFileSync('components/MobileNav.tsx', 'utf8');
  assert.match(trigger, /min-h-11 min-w-11/);
  const items = readFileSync('components/NavItems.tsx', 'utf8');
  assert.match(items, /href=\{item\.href\}[^>]*className=\{classes\(active,/);
  assert.match(items, /href=\{child\.href\}[^>]*className=\{classes\(childActive,/);
  assert.match(items, /function classes\([\s\S]*?\bflex min-h-11 items-center\b/);
});

test('la barra de Biblioteca conserva el tamaño táctil de Aprender', () => {
  const tabs = readFileSync('components/knowledge/KnowledgeHubTabs.tsx', 'utf8');
  assert.match(tabs, /href: '\/inversores\/aprender'/);
  assert.match(tabs, /href=\{tab\.href\}[^>]*inline-flex min-h-11\b[^>]*items-center/);
});
