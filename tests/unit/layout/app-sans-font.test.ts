import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

/**
 * La app autenticada usa la misma Manrope que landing y auth. El mono
 * sigue en la pila del sistema. next/font no corre en Vitest: el contrato
 * se lee del fuente.
 */
describe('sans de la app', () => {
    const layout = readFileSync('app/layout.tsx', 'utf8');
    const css = readFileSync('app/globals.css', 'utf8');
    const sans = readFileSync('lib/public-fonts.ts', 'utf8');
    const editorial = readFileSync('lib/public-fonts-editorial-italic.ts', 'utf8');

    it('Manrope variable es el token sans, declarado en el html, y el mono no cambia', () => {
        expect(sans).toContain('src: "../app/fonts/Manrope-Variable.woff2"');
        expect(sans).toContain('weight: "200 800"');
        expect(sans).toContain('display: "swap"');
        expect(sans).toContain('variable: "--font-manrope"');
        expect(layout).toContain('publicSans.variable');
        expect(layout).toContain('font-sans');
        expect(css).toMatch(/--font-sans:\s*var\(--font-manrope,/);
        expect(css).toMatch(/--font-mono:\s*ui-monospace/);
        expect(css).not.toMatch(/--font-mono:[^;]*Manrope/);
    });

    it('la serif editorial carga la cursiva real en woff2, peso 400', () => {
        expect(editorial).toContain('src: "../app/fonts/InstrumentSerif-Italic.woff2"');
        expect(editorial).toContain('style: "italic"');
        expect(editorial).toContain('weight: "400"');
        expect(editorial).toContain('display: "optional"');
        expect(editorial).not.toContain('.ttf');
    });
});
