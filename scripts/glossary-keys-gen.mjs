/**
 * Genera lib/glossary-keys.generated.ts: mapa estatico GlossaryKey ->
 * claves i18n del area glossary. TranslationKey prohibe claves dinamicas;
 * el precedente es lib/market/live-quote-instrument-keys.generated.ts.
 * Fuente: lib/i18n/messages/es/glossary.json (referencia completa).
 * Ejecutar: node scripts/glossary-keys-gen.mjs
 */
import { readFileSync, writeFileSync } from 'node:fs';

const es = JSON.parse(readFileSync('lib/i18n/messages/es/glossary.json', 'utf8'));
const FIELDS = ['term', 'short', 'source', 'advantages', 'disadvantages', 'example'];

const keys = Object.keys(es).sort();
const lines = [];
lines.push('/**');
lines.push(' * GENERADO por scripts/glossary-keys-gen.mjs: mapa estatico GlossaryKey ->');
lines.push(' * claves i18n del area glossary. TranslationKey prohibe claves dinamicas;');
lines.push(' * el precedente es lib/market/live-quote-instrument-keys.generated.ts.');
lines.push(' * Fuente: lib/i18n/messages/es/glossary.json (referencia completa).');
lines.push(' */');
lines.push('');
lines.push("import type { TranslationKey } from './i18n/t.ts';");
lines.push('');
lines.push('export interface GlossaryKeyMapEntry {');
lines.push('    term: TranslationKey;');
lines.push('    short: TranslationKey;');
lines.push('    source?: TranslationKey;');
lines.push('    advantages?: TranslationKey;');
lines.push('    disadvantages?: TranslationKey;');
lines.push('    example?: TranslationKey;');
lines.push('}');
lines.push('');
lines.push('export const GLOSSARY_KEYS = {');
for (const k of keys) {
    const entry = es[k];
    if (typeof entry !== 'object' || entry === null) continue; // source_label y metadatos sueltos
    const parts = [];
    for (const f of FIELDS) {
        if (typeof entry[f] === 'string') parts.push(`${f}: 'glossary.${k}.${f}'`);
    }
    lines.push(`    ${JSON.stringify(k)}: { ${parts.join(', ')} },`);
}
lines.push('} as const satisfies Record<string, GlossaryKeyMapEntry>;');
lines.push('');
lines.push('export type GlossaryGeneratedKey = keyof typeof GLOSSARY_KEYS;');
lines.push('');
writeFileSync('lib/glossary-keys.generated.ts', lines.join('\n'));
console.log('glossary-keys.generated.ts:', keys.length, 'entradas');
