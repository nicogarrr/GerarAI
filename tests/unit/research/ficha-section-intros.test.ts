import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Auditoría visual 2026-12-12: cada sección de las 3 pestañas de la ficha
// abre con una frase en lenguaje llano bajo su h2 (visible en móvil, nunca
// en un title= de hover). La página es un RSC async no montable en vitest:
// se guarda por inspección estructural + paridad i18n es/en.
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

// Ids de sección declarados en la página (optionalSection + secciones con id).
const sectionIds = [
    ...page.matchAll(/optionalSection\('([a-z-]+)'/g),
    ...page.matchAll(/\{ id: '([a-z-]+)', title:/g),
].map((match) => match[1]);

// Mapa id -> clave i18n declarado en SECTION_INTRO_KEYS.
const introBlock = page.slice(page.indexOf('const SECTION_INTRO_KEYS'), page.indexOf('};', page.indexOf('const SECTION_INTRO_KEYS')));
const introById = new Map(
    [...introBlock.matchAll(/'?([a-z-]+)'?: 'research\.fichaSecIntro\.([A-Za-z]+)'/g)].map((match) => [match[1], match[2]]),
);

describe('ficha: intro en lenguaje llano por sección', () => {
    it('toda sección de las 3 pestañas tiene intro declarada', () => {
        expect(sectionIds.length).toBeGreaterThanOrEqual(20);
        for (const id of sectionIds) {
            expect(introById.has(id), `sección sin intro: ${id}`).toBe(true);
        }
    });

    it('cada intro existe en es y en, sin jerga de título repetida', () => {
        for (const key of introById.values()) {
            expect(typeof es.fichaSecIntro[key], `es ${key}`).toBe('string');
            expect(es.fichaSecIntro[key].length).toBeGreaterThan(30);
            expect(typeof en.fichaSecIntro[key], `en ${key}`).toBe('string');
            expect(en.fichaSecIntro[key].length).toBeGreaterThan(30);
            expect(en.fichaSecIntro[key]).not.toBe(es.fichaSecIntro[key]);
        }
    });

    it('la intro se pinta bajo el h2, no en un title= de hover', () => {
        expect(page).toContain('SECTION_INTRO_KEYS[section.id]');
        expect(page).not.toContain('title={t(SECTION_INTRO_KEYS');
    });
});
