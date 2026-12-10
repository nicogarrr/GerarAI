import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Rendimiento: los componentes del shell autenticado se cargan en TODAS las
// páginas. Un `import { toast } from 'sonner'` ahí mete sonner (~20 KB min)
// en la primera carga autenticada. Deben usar `lazyToast` (@/lib/lazy-toast),
// que carga sonner la primera vez que se muestra un toast.
const SHELL_COMPONENTS = [
  'components/UserDropdown.tsx',
  'components/Header.tsx',
  'components/layout/Sidebar.tsx',
  'components/layout/BottomNav.tsx',
  'components/OnlineBanner.tsx',
  'components/brain/GlobalBrain.tsx',
];

for (const file of SHELL_COMPONENTS) {
  test(`${file} no importa sonner directo (usa lazyToast)`, () => {
    const src = readFileSync(file, 'utf8');
    assert.ok(
      !/from ['"]sonner['"]/.test(src),
      `${file} importa sonner: cámbialo por lazyToast de @/lib/lazy-toast`,
    );
  });
}
