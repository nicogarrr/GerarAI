import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

/**
 * Revisor visual (producción, gerarai.es/en a 320 CSS px): el CTA principal
 * «Try the demo — no account needed» heredaba whitespace-nowrap de
 * buttonVariants, su borde llegaba a x336,6 y forzaba scroll lateral de
 * toda la página (337 px de scroll para 320 visibles). El CTA envuelve el
 * texto, se acota al 100 % del contenedor y conserva icono y tap target
 * (44 px), con la convención de botón envolvente del repo
 * (PlanContributionButton: h-auto + min-h + whitespace-normal + py-2 +
 * text-center). El nowrap global de buttonVariants no se toca: el resto
 * de CTAs cortos sí caben y lo agradecen.
 */
describe('landing /en a 320 px: el CTA de la demo envuelve y no fuerza scroll lateral', () => {
    const page = readFileSync('app/(public)/en/page.tsx', 'utf8');
    // El bloque del CTA hero: primer LocaleBoundaryLink, el del texto largo.
    const heroCta = page.match(/<LocaleBoundaryLink[\s\S]*?Try the demo — no account needed[\s\S]*?<\/LocaleBoundaryLink>/)?.[0] ?? '';

    it('envuelve el texto y se acota al ancho del contenedor', () => {
        expect(heroCta).not.toBe('');
        expect(heroCta).toContain('whitespace-normal');
        expect(heroCta).toContain('max-w-full');
        // Altura fluida: un h-11 fijo recortaría la segunda línea al envolver.
        expect(heroCta).toContain('h-auto');
        expect(heroCta).not.toMatch(/'h-11'/);
    });

    it('«Versión en español» es la acción explícita del selector (escribe cookie ES), no un enlace pasivo a /', () => {
        // Con preferencia EN, un enlace pasivo a «/» aterriza en inglés
        // (HOLD de C5 v3, 16-dic-2026): el enlace hace lo mismo que el
        // selector de la cabecera.
        expect(page).toContain('<PublicLanguageSwitcher');
        expect(page).toContain('label="Versión en español"');
        const block = page.match(/Versión en español[\s\S]{0,80}/)?.[0] ?? '';
        expect(block).not.toContain('href="/"');
    });

    it('conserva el tap target de 44 px y el icono', () => {
        expect(heroCta).toContain('min-h-11');
        expect(heroCta).toContain('<ArrowRight');
    });
});

describe('landing /en a 320 px con letra muy grande (125%): el CTA de alta también cabe', () => {
    const page = readFileSync('app/(public)/en/page.tsx', 'utf8');
    const signupCta = [...page.matchAll(/<LocaleBoundaryLink\b[\s\S]*?<\/LocaleBoundaryLink>/g)]
        .map(([link]) => link)
        .find((link) => link.includes('href="/sign-up"') && link.includes('Request free beta access')) ?? '';

    it('limita el ancho, permite dos líneas y conserva el mínimo táctil', () => {
        expect(signupCta).not.toBe('');
        expect(signupCta).toContain('max-w-full');
        expect(signupCta).toContain('whitespace-normal');
        expect(signupCta).toContain('h-auto');
        expect(signupCta).toContain('min-h-11');
        expect(signupCta).not.toMatch(/'h-11'/);
    });
});
