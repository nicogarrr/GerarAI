/** Generate the English value table using Spanish's existing key structure. */
import { readFileSync, writeFileSync, readdirSync } from 'node:fs';
import { resolve, sep } from 'node:path';
import { pathToFileURL } from 'node:url';
const root = new URL('../lib/i18n/messages/', import.meta.url);
// messagesRoot opcional: check-i18n lo pasa con su ROOT (cwd) para que el
// compacto esperado salga del mismo arbol que se esta comprobando; sin el,
// el generador leia siempre el repo real y los fixtures minimos de los
// guards de check-i18n comparaban contra el compacto de produccion.
export function compactEnglish(messagesRoot) {
  const base = messagesRoot
    ? pathToFileURL(resolve(messagesRoot) + sep)
    : root;
  const result = {};
  for (const file of readdirSync(new URL('es/', base)).filter(f => f.endsWith('.json')).sort()) {
    const es = JSON.parse(readFileSync(new URL(`es/${file}`, base), 'utf8'));
    const en = JSON.parse(readFileSync(new URL(`en/${file}`, base), 'utf8'));
    const values = [];
    function visit(reference, translated) {
      if (typeof reference === 'string') {
        if (translated !== undefined && typeof translated !== 'string') throw new Error(`Invalid English leaf in ${file}`);
        values.push(translated ?? null);
        return;
      }
      for (const key of Object.keys(translated ?? {})) {
        if (!(key in reference)) throw new Error(`Unknown English key ${file}:${key}`);
      }
      for (const [key, value] of Object.entries(reference)) visit(value, translated?.[key]);
    }
    visit(es, en);
    result[file.slice(0, -5)] = values;
  }
  // Serialización estable y que se pueda fusionar: una área por línea, con
  // las áreas ordenadas. Los valores de cada área son POSICIONALES (la
  // posición n-ésima corresponde a la n-ésima hoja del español, en el orden
  // de recorrido de lib/i18n/messages/index.ts), así que NO se ordenan: solo
  // el orden de las áreas es determinista. Antes todo el fichero era una
  // única línea de ~329 KB, por lo que cualquier cambio en cualquier área
  // (incluso en áreas distintas) chocaba en el merge: 6 de los últimos 20
  // merges «gate» (#7065, #7098, #7100, #7127…) traían conflicto justo aquí.
  // Con una línea por área, dos ramas que tocan áreas distintas fusionan
  // limpias; solo un cambio en la misma área sigue conflictuando, que es el
  // conflicto real. El formato sigue siendo JSON válido y los consumidores
  // (en-compact.ts / en-compact.browser.ts) lo leen con JSON.parse, así que
  // el cambio de layout no afecta al runtime. El coste es de ~1 byte por
  // área (el salto de línea), muy por debajo del guard de tamaño del test.
  const areas = Object.keys(result).sort();
  const lines = areas.map((area) => `${JSON.stringify(area)}:${JSON.stringify(result[area])}`);
  return `{\n${lines.join(',\n')}\n}\n`;
}
if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  writeFileSync(new URL('en.compact.json', root), compactEnglish());
}
