/**
 * Copy del aviso de año vacío en /export (journal.emptyYear):
 * las posiciones NO se filtran por año en export.py, así que la frase
 * no puede prometer «posiciones» junto a un año. Regresión del fix de
 * copy tras #6626: la frase lista operaciones, aportaciones y decisiones.
 */
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const es = readFileSync('lib/i18n/messages/es/export.json', 'utf8');
const en = readFileSync('lib/i18n/messages/en/export.json', 'utf8');

describe('journal.emptyYear: el aviso de año vacío no promete posiciones por año', () => {
    it('es: sin «posiciones», con operaciones, aportaciones y decisiones', () => {
        expect(es).toContain('no hay operaciones, aportaciones ni decisiones ese año');
        expect(es).not.toContain('posiciones, aportaciones');
    });
    it('en: sin «positions», con transactions, contributions y decisions', () => {
        expect(en).toContain('no transactions, contributions or decisions that year');
        expect(en).not.toContain('positions, contributions');
    });
});
