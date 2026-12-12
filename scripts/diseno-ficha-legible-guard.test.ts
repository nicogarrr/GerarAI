import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Orden de Nicolas 2026-12-12: «quita todo ese texto pequeno que no sirve».
// Ficha (3 pestanas): precio y veredicto grandes, notas y avisos de
// honestidad a 14px (se leen, no se esconden), enlaces tactiles de 44px
// tambien en escritorio. Sin quitar cifras, procedencia ni avisos.
const files = [
    'components/research/FairValueCard.tsx',
    'components/research/FairValueWarnings.tsx',
    'components/research/CompanyPositionPanel.tsx',
    'components/research/CompanyHeaderQuote.tsx',
    'components/research/QuickGlancePanel.tsx',
];

test('ficha sin texto pequeno en cabecera, veredicto, posicion y vistazo', () => {
    for (const file of files) {
        const src = readFileSync(file, 'utf8');
        assert.doesNotMatch(src, /text-xs/, file);
        assert.doesNotMatch(src, /text-\[1[01]px\]/, file);
    }
});

test('el veredicto manda y los enlaces son tactiles de 44px siempre', () => {
    const card = readFileSync(files[0], 'utf8');
    assert.match(card, /text-3xl sm:text-4xl font-bold/);
    assert.doesNotMatch(card, /sm:min-h-0/);
    // Procedencia, rango, margen y avisos siguen en la tarjeta.
    for (const id of ['fair-value-range', 'fair-value-margin', 'fair-value-expected-note', 'fair-value-plausibility-warning']) {
        assert.match(card, new RegExp(`data-testid="${id}"`), id);
    }
});
