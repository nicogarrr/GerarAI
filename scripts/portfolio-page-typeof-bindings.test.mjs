import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

// Regresión: la página de cartera anota tipos con `typeof <acción>` (el
// objeto `tolerant` del streaming). Si la importación cambia (p. ej. la
// lectura estricta del tearsheet) y la anotación sigue nombrando el binding
// antiguo, vitest no lo ve (transpila sin tipos y mockea el módulo entero) y
// solo tsc lo caza (TS2552 en main, 11-dic-2026). Este guarda exige que todo
// identificador usado en `typeof X` de la página esté importado en ella.

const page = readFileSync('app/(root)/portfolio/page.tsx', 'utf8');

function importedNames(source) {
  const names = new Set();
  for (const match of source.matchAll(/import\s+(?:type\s+)?([^;]*?)\s+from\s+['"][^'"]+['"]/g)) {
    const clause = match[1];
    const named = /\{([^}]*)\}/.exec(clause);
    if (named) {
      for (const part of named[1].split(',')) {
        const cleaned = part.trim().replace(/^type\s+/, '');
        if (!cleaned) continue;
        const alias = /\bas\s+([\w$]+)\s*$/.exec(cleaned);
        names.add(alias ? alias[1] : cleaned);
      }
    }
    const defaultPart = clause.replace(/\{[^}]*\}/, '').replace(/^\s*type\s+/, '').trim().replace(/,$/, '');
    if (defaultPart && !defaultPart.startsWith('*')) names.add(defaultPart);
    const namespace = /\*\s+as\s+([\w$]+)/.exec(clause);
    if (namespace) names.add(namespace[1]);
  }
  return names;
}

test('todo `typeof X` de la página de cartera nombra un binding importado', () => {
  const imports = importedNames(page);
  const typeofs = [...page.matchAll(/typeof\s+([A-Za-z_$][\w$]*)/g)].map((m) => m[1]);
  assert.ok(typeofs.length > 0, 'la página debe seguir anotando con typeof (si cambia el patrón, revisa este guarda)');
  const missing = [...new Set(typeofs)].filter((name) => !imports.has(name));
  assert.deepEqual(missing, [], `typeof sin importación en portfolio/page.tsx: ${missing.join(', ')}`);
});
