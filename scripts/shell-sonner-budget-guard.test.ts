import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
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

// La misma regla vale para cualquier ruta, no solo el shell: sonner ya viaja
// como chunk diferido del Toaster (components/ui/lazy-toaster.tsx, ~34,7 KB
// min / 9,8 KB gzip medidos en lib/lazy-toast.ts), así que un import directo
// en un componente de ruta lo vuelve a meter en el JS de primera carga de
// esa ruta. Pasaba en Cartera (ExportActivitiesButton, dentro de
// PortfolioHoldings) y en proPicks (EnhancedProPicksContent): los dos únicos
// imports directos que quedaban fuera del Toaster. `import type` no emite
// código y se permite.
const SONNER_ALLOWED = new Set(['components/ui/sonner.tsx']);

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = `${dir}/${entry.name}`;
    if (entry.isDirectory()) return sourceFiles(path);
    return /\.(ts|tsx)$/.test(entry.name) ? [path] : [];
  });
}

test('ningún componente de app/components importa sonner directo (usa lazyToast)', () => {
  const offenders = [...sourceFiles('app'), ...sourceFiles('components')]
    .filter((file) => !SONNER_ALLOWED.has(file))
    .filter((file) =>
      readFileSync(file, 'utf8')
        .split('\n')
        .some((line) => /from ['"]sonner['"]/.test(line) && !/^\s*import\s+type\b/.test(line)),
    );
  assert.deepEqual(
    offenders,
    [],
    `importan sonner directo y lo meten en la primera carga de su ruta: ${offenders.join(', ')} — usa lazyToast de @/lib/lazy-toast`,
  );
});
