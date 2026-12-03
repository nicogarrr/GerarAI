import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// Vista de valoración de /research/[ticker] (triaje a11y 3-dic-2026 sobre el
// árbol): el form de guardar el desglose SOTP lleva nombre accesible.
// El borrado YA NO es un form: la reserva del auditor en #6661 era que el
// form de borrado no era interactuable por teclado (submit sr-only +
// aria-hidden + tabIndex={-1} que solo disparaba el ConfirmDialog). Se
// refactorizó al patrón del resto de borrados del repo
// (DeleteKnowledgeButton): botón visible -> ConfirmDialog -> mutación
// directa con error en línea role="alert". Estos pines bloquean la
// regresión a un submit oculto.
const sotp = readFileSync('components/research/SotpBreakdownSection.tsx', 'utf8');
const del = readFileSync('components/research/DeleteSotpResultButton.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

const linesWith = (source: string, needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('SOTP: el form de guardar lleva su nombre accesible en la línea de su acción', () => {
    it('el form de guardar el desglose (dentro del <details>)', () => {
        const lines = linesWith(sotp, 'saveSotpResult.bind(null, ticker, counts)');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={t('research.sotp.saveFormAria')}");
    });
});

describe('SOTP: el borrado es operable por teclado (sin submit oculto)', () => {
    it('ya no hay MutationForm de transporte en el borrado', () => {
        expect(del).not.toContain('<MutationForm');
        expect(del).not.toContain("import { MutationForm }");
        expect(del).not.toContain('deleteSotpResult.bind');
    });

    it('ningún control escondido: sin aria-hidden, sin tabIndex=-1, sin submit sr-only', () => {
        expect(del).not.toContain('aria-hidden="true"');
        expect(del).not.toContain('tabIndex={-1}');
        expect(del).not.toContain('type="submit"');
        expect(del).not.toContain('submitRef');
    });

    it('el botón visible abre el diálogo y la confirmación dispara la mutación', () => {
        expect(del).toContain('onClick={() => setConfirmOpen(true)}');
        expect(del).toContain('onConfirm={handleDelete}');
        expect(del).toContain('await deleteSotpResult(ticker)');
    });

    it('el error queda en línea con role="alert" y un { ok: false } nunca celebra', () => {
        expect(del).toContain('role="alert"');
        expect(del).toContain('result.ok === false');
        expect(del).toContain("toast.success(t('research.sotp.deleted'))");
    });
});

describe('SOTP: la clave del form de guardar existe en es y en con valores exactos', () => {
    it('saveFormAria', () => {
        expect(es.sotp.saveFormAria).toBe('Guardar el desglose por partes');
        expect(en.sotp.saveFormAria).toBe('Save the sum-of-the-parts breakdown');
    });
});
