/**
 * Guard móvil (A19): ningún campo de texto puede bajar de 16 px en móvil,
 * porque iOS Safari hace zoom automático al enfocar un input con
 * font-size < 16 px y descoloca la página. El patrón de la casa es
 * `text-base` en móvil y `sm:text-sm`/`md:text-sm` en pantallas grandes
 * (Input/Textarea ya lo traen; el riesgo es el className que lo pisa,
 * como hacía el buscador de /research con un `text-sm` pelado).
 * Ejecutar: node --experimental-strip-types --test scripts/ios-zoom-input-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const FIELD = /<(input|select|textarea|Input|Textarea|TickerSearchInput)\b[^>]*?className="([^"]*)"/gs;
const SMALL = /^(text-xs|text-sm|text-\[1[0-4]px\])$/;

function tsxFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return tsxFiles(path);
    return entry.name.endsWith('.tsx') ? [path] : [];
  });
}

describe('Móvil: campos sin zoom automático de iOS (>=16 px)', () => {
  it('ningún input/select/textarea pisa el tamaño con text-xs/text-sm sin text-base', () => {
    const violations: string[] = [];
    for (const file of [...tsxFiles('app'), ...tsxFiles('components')]) {
      const source = readFileSync(file, 'utf8');
      for (const match of source.matchAll(FIELD)) {
        const classes = match[2].split(/\s+/);
        if (classes.some((c) => SMALL.test(c)) && !classes.includes('text-base')) {
          violations.push(`${file}: <${match[1]} className="${match[2]}">`);
        }
      }
    }
    assert.deepEqual(violations, [], `campos que disparan zoom en iOS:\n${violations.join('\n')}`);
  });
});
