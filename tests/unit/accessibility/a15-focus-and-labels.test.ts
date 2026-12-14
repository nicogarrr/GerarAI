import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// A15 accesibilidad: un control `sr-only` recibe el foco de teclado pero su
// caja de 1px no puede mostrar el anillo global de :focus-visible; la
// etiqueta visible que lo envuelve tiene que pintarlo con has-[:focus-visible].
// Y ningún campo puede depender solo del placeholder como nombre accesible.

const read = (path: string) => readFileSync(path, 'utf8');

describe('A15: foco visible en controles sr-only', () => {
    it('los tres grupos de radios del screener pintan el anillo en la etiqueta', () => {
        const src = read('components/screeners/FilterFields.tsx');
        const rings = src.match(/has-\[:focus-visible\]:outline-teal-400/g) ?? [];
        expect(rings.length).toBeGreaterThanOrEqual(3);
    });

    it('FileUploadInput pinta el anillo en la etiqueta visible (group-has)', () => {
        const src = read('components/forms/FileUploadInput.tsx');
        expect(src).toContain('group-has-[:focus-visible]:outline-teal-400');
    });

    it('el input file de ImportImageButton no es una parada de tabulación invisible duplicada', () => {
        const src = read('components/portfolio/ImportImageButton.tsx');
        const input = src.match(/<input[^>]*type="file"[^>]*>/)?.[0] ?? '';
        expect(input).toContain('tabIndex={-1}');
        expect(input).toContain('className="sr-only"');
    });
});

describe('A15: campos con etiqueta, no solo placeholder', () => {
    it('corregir un principio (Biblioteca) etiqueta los cuatro campos', () => {
        const src = read('app/(root)/knowledge/page.tsx');
        for (const key of ['knowledge.principleLabel', 'knowledge.categoryLabel', 'knowledge.conditionsPlaceholder', 'knowledge.exceptionsPlaceholder']) {
            expect(src).toContain(`{t('${key}')}<`);
        }
    });

    it('añadir fuente (ficha) etiqueta título, URL y tipo de fuente', () => {
        const src = read('app/(root)/research/[ticker]/page.tsx');
        for (const key of ['research.fichaDocTitlePh', 'research.fichaDocUrlLabel', 'research.fichaDocSourceTypeLabel']) {
            expect(src).toContain(`{t('${key}')}<Input`);
        }
    });
});
