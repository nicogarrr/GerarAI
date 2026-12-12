import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import { contrastRatio } from './contrast-helpers';

// A15 accesibilidad: ratios medidos con los tokens reales de globals.css
// (gray-500=#a1a1aa, gray-600=#3f3f46, gray-700=#27272a, fondo #0a0a0b;
// blue-600 está redefinido a #6366f1). La paginación deshabilitada en
// gray-600/700 medía 1,9/1,3:1 (invisible aunque WCAG exima lo deshabilitado:
// el usuario no puede leer «Anterior»), y el blanco sobre teal-600 al hover
// y sobre blue-600/blue-500 no llegaba a AA (4,5:1) en texto de 14px.

const read = (path: string) => readFileSync(path, 'utf8');

describe('A15: contraste AA en paginación y botones sólidos', () => {
    it('los ratios que motivan el cambio', () => {
        expect(contrastRatio('#3f3f46', '#0a0a0b')).toBeLessThan(2);
        expect(contrastRatio('#27272a', '#0a0a0b')).toBeLessThan(1.5);
        expect(contrastRatio('#a1a1aa', '#0a0a0b')).toBeGreaterThan(4.5);
        expect(contrastRatio('#ffffff', '#0d9488')).toBeLessThan(4.5); // teal-600
        expect(contrastRatio('#ffffff', '#0f766e')).toBeGreaterThan(4.5); // teal-700
        expect(contrastRatio('#ffffff', '#6366f1')).toBeLessThan(4.5); // blue-600 redefinido
        expect(contrastRatio('#ffffff', '#4f46e5')).toBeGreaterThan(4.5); // indigo-600
    });

    it('ningún paginador pinta el estado deshabilitado en gray-600/700', () => {
        for (const path of [
            'app/(root)/temas/page.tsx',
            'app/(root)/inversores/_components/PaginationNav.tsx',
            'components/research/NewsEventsFlow.tsx',
            'components/research/ShareCapitalPanel.tsx',
        ]) {
            const src = read(path);
            expect(src, path).not.toMatch(/text-gray-[67]00/);
            expect(src, path).toContain('text-gray-500');
        }
    });

    it('sin blanco sobre teal-600/blue-600 en los botones corregidos', () => {
        for (const path of [
            'components/research/ThesisCommunityCard.tsx',
            'components/settings/UsernameForm.tsx',
            'components/brain/GlobalBrainPanel.tsx',
            'components/calendar/FollowedEarningsList.tsx',
        ]) {
            const src = read(path);
            expect(src, path).not.toMatch(/bg-(?:teal|blue)-600[^']*text-white|text-white[^']*hover:bg-(?:teal|blue)-[56]00/);
        }
    });
});
