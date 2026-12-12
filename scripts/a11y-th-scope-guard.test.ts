import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';

// WCAG 1.3.1 (info y relaciones): sin `scope`, el lector de pantalla no
// asocia la cabecera con su columna y la tabla se anuncia como celdas
// sueltas. TableHead (components/ui/table.tsx) ya pone scope="col" por
// defecto; este guard cubre los <th> escritos a mano, que es donde se
// colaban (47 en impuestos, dividendos, forecast, insiders, what-if...).
// Si el <th> rotula la fila, scope="row" tambien vale: lo que se exige es
// que el scope este declarado, no un valor concreto.

function tsxFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return tsxFiles(path);
    return entry.name.endsWith('.tsx') ? [path] : [];
  });
}

test('a11y: todo <th> escrito a mano declara scope', () => {
  const offenders: string[] = [];
  for (const file of [...tsxFiles('app'), ...tsxFiles('components')]) {
    const src = readFileSync(file, 'utf8');
    for (const match of src.matchAll(/<th\b[^>]*>/g)) {
      if (!/\bscope=/.test(match[0])) {
        const line = src.slice(0, match.index).split('\n').length;
        offenders.push(`${file}:${line} ${match[0].slice(0, 80)}`);
      }
    }
  }
  assert.deepEqual(
    offenders,
    [],
    `cabeceras <th> sin scope (el lector de pantalla no las asocia a su columna):\n${offenders.join('\n')}`,
  );
});
