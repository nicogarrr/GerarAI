import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Rendimiento: sonner (~34 KB min) no pertenece al JS de primera carga del
// shell. El layout raíz monta `LazyToaster`, que lo carga tras la hidratación
// con next/dynamic (ssr: false). Si alguien vuelve a importar
// `components/ui/sonner` desde el layout, sonner reaparece en TODAS las rutas.
test('el layout raíz monta el Toaster diferido, no sonner directo', () => {
  const layout = readFileSync('app/layout.tsx', 'utf8');
  assert.ok(
    layout.includes('components/ui/lazy-toaster'),
    'app/layout.tsx debe montar LazyToaster',
  );
  assert.ok(
    !layout.includes('components/ui/sonner'),
    'app/layout.tsx no debe importar components/ui/sonner (metería sonner en el shell)',
  );
});

test('LazyToaster difiere sonner con next/dynamic sin SSR', () => {
  const lazy = readFileSync('components/ui/lazy-toaster.tsx', 'utf8');
  assert.ok(lazy.includes('next/dynamic'));
  assert.ok(lazy.includes('ssr: false'));
  assert.ok(lazy.includes("import('./sonner')"));
});
