import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// Vista de valoración de /research/[ticker] (triaje a11y 3-dic-2026 sobre el
// árbol): dentro del <details> «Crear/Editar» de SotpBreakdownSection
// conviven el form de guardar el desglose SOTP (siempre) y, cuando hay
// desglose guardado, el form de borrado de DeleteSotpResultButton (montado
// junto al botón visible; la mutación solo corre tras confirmar). Sin nombre
// accesible, un lector de pantalla anuncia dos landmarks «form» idénticos.
// El de guardar usa una clave dedicada; el de borrado reusa el texto visible
// del botón (research.sotp.delete).
const sotp = readFileSync('components/research/SotpBreakdownSection.tsx', 'utf8');
const del = readFileSync('components/research/DeleteSotpResultButton.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

const linesWith = (source: string, needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('SOTP: cada formulario lleva su nombre accesible en la línea de su acción', () => {
    it('el form de guardar el desglose (dentro del <details>)', () => {
        const lines = linesWith(sotp, 'saveSotpResult.bind(null, ticker, counts)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('research.sotp.saveFormAria')}");
    });

    it('el form de borrado (montado junto al guardar cuando hay desglose)', () => {
        const lines = linesWith(del, 'deleteSotpResult.bind(null, ticker)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('research.sotp.delete')}");
    });

    it('los dos nombres son claves distintas (no colisionan)', () => {
        expect(es.sotp.saveFormAria).not.toBe(es.sotp.delete);
        expect(en.sotp.saveFormAria).not.toBe(en.sotp.delete);
    });
});

describe('SOTP: la clave nueva existe en es y en con valores exactos', () => {
    it('saveFormAria', () => {
        expect(es.sotp.saveFormAria).toBe('Guardar el desglose por partes');
        expect(en.sotp.saveFormAria).toBe('Save the sum-of-the-parts breakdown');
    });
});
