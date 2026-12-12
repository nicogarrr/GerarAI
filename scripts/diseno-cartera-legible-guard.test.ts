import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Orden de Nicolas 2026-12-12: «quita todo ese texto pequeno que no sirve».
// Cartera: cifra principal grande, nada de texto a 12px ni etiquetas en
// mayusculas diminutas ni marcas de agua decorativas. Sin quitar cifras,
// avisos de honestidad ni funcionalidad: solo jerarquia y legibilidad.
const files = [
    'components/portfolio/PortfolioSummary.tsx',
    'components/portfolio/PortfolioAtAGlance.tsx',
    'components/portfolio/PortfolioHoldings.tsx',
];

test('cartera sin texto pequeno: ningun text-xs en resumen, vistazo y posiciones', () => {
    for (const file of files) {
        const src = readFileSync(file, 'utf8');
        assert.doesNotMatch(src, /text-xs/, file);
        assert.doesNotMatch(src, /text-\[1[01]px\]/, file);
    }
});

test('el neto manda: text-3xl/4xl y sin marcas de agua decorativas', () => {
    const summary = readFileSync(files[0], 'utf8');
    assert.match(summary, /text-3xl sm:text-4xl font-bold/);
    assert.doesNotMatch(summary, /opacity-10/);
    assert.doesNotMatch(summary, /uppercase tracking-wider/);
    // Fecha y ambito siguen visibles (una linea, testids intactos).
    assert.match(summary, /data-testid="portfolio-valued-at"/);
    assert.match(summary, /data-testid="portfolio-scope"/);
});
