/**
 * Contraste de tokens (WCAG 2.2): la tinta secundaria y los bordes que
 * identifican controles no pueden volver a caer bajo AA / SC 1.4.11.
 * Antes de este guard, --input era blanco al 8 % (~1,2:1), los campos
 * .form-* e Input usaban gray-700/600 (1,33-1,89:1) y la rampa amber
 * neutralizada dejaba amber-500 en 4,09:1 como texto normal.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
const css = readFileSync(join(ROOT, 'app/globals.css'), 'utf8');

function token(name: string, source = css): string {
    const match = new RegExp(`${name}:\\s*(#[0-9a-fA-F]{6})`).exec(source);
    if (!match) throw new Error(`token ${name} no encontrado como hex en globals.css`);
    return match[1];
}

function luminance(hex: string): number {
    const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(a: string, b: string): number {
    const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
}

const SURFACES = ['--color-surface-0', '--color-surface-1', '--color-surface-2'];

describe('contraste de tokens del sistema', () => {
    it.each(SURFACES)('tinta secundaria y semantica AA (4,5:1) sobre %s', (surface) => {
        const bg = token(surface);
        for (const ink of ['--color-gray-500', '--color-gray-400', '--color-good', '--color-bad', '--color-info', '--color-amber-500', '--color-yellow-500', '--color-teal-400']) {
            expect(ratio(token(ink), bg), `${ink} sobre ${surface}`).toBeGreaterThanOrEqual(4.5);
        }
    });

    it.each(SURFACES)('borde de control 3:1 (SC 1.4.11) sobre %s', (surface) => {
        const bg = token(surface);
        expect(ratio(token('--color-border-strong'), bg)).toBeGreaterThanOrEqual(3);
        expect(ratio(token('--input'), bg)).toBeGreaterThanOrEqual(3);
        expect(ratio(token('--ring'), bg)).toBeGreaterThanOrEqual(3);
    });

    it.each(SURFACES)('modo claro: tinta y foco legibles sobre %s', (surface) => {
        const light = /\[data-appearance-preview="light"\]\s*\{([^}]+)\}/.exec(css)?.[1];
        expect(light).toBeDefined();
        const bg = token(surface, light);
        for (const ink of ['--foreground', '--muted-foreground', '--color-ink-heading', '--color-ink-emphasis', '--color-ink-maximum', '--color-accent-ink', '--color-chrome-ink', '--color-chrome-level', '--color-feedback-error-ink']) {
            expect(ratio(token(ink, light), bg), `${ink} sobre ${surface}`).toBeGreaterThanOrEqual(4.5);
        }
        for (const role of ['--color-border-strong', '--ring', '--color-nav-active', '--color-choice-border', '--color-accent-border-strong']) {
            expect(ratio(token(role, light), bg), `${role} sobre ${surface}`).toBeGreaterThanOrEqual(3);
        }
    });

    it('modo claro: la inicial del avatar y el borde del buscador conservan contraste', () => {
        const light = /\[data-appearance-preview="light"\]\s*\{([^}]+)\}/.exec(css)?.[1];
        expect(light).toBeDefined();
        expect(ratio(token('--color-chrome-avatar-ink', light), token('--color-chrome-avatar', light))).toBeGreaterThanOrEqual(4.5);
        expect(ratio(token('--color-chrome-search-border', light), token('--color-surface-2', light))).toBeGreaterThanOrEqual(3);
    });

    it('modo claro: tinta blanca del botón fuerte y su hover mantienen AA', () => {
        const light = /\[data-appearance-preview="light"\]\s*\{([^}]+)\}/.exec(css)?.[1];
        expect(light).toBeDefined();
        for (const bg of ['--color-action-strong', '--color-action-strong-hover']) {
            expect(ratio('#ffffff', token(bg, light))).toBeGreaterThanOrEqual(4.5);
        }
    });

    it('primario y destructivo: tinta encima AA', () => {
        expect(ratio(token('--primary-foreground'), token('--primary'))).toBeGreaterThanOrEqual(4.5);
    });

    it('los campos del sistema usan el borde de control, no el separador', () => {
        const input = readFileSync(join(ROOT, 'components/ui/input.tsx'), 'utf8');
        const button = readFileSync(join(ROOT, 'components/ui/button.tsx'), 'utf8');
        expect(input).toContain('border-border-strong');
        expect(button).toContain('border-border-strong');
        expect(css).not.toMatch(/\.form-input \{[^}]*border-gray-600/);
    });

    it('foco visible global y modos de contraste del sistema presentes', () => {
        expect(css).toContain(':focus-visible');
        expect(css).toContain('@media (forced-colors: active)');
        expect(css).toContain('@media (prefers-contrast: more)');
        expect(css).toContain('@media (prefers-reduced-motion: reduce)');
    });
});
