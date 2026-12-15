import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
    ACCESSIBILITY_EARLY_SCRIPT,
    ACCESSIBILITY_STORAGE_KEY,
    applyAccessibilityPreferences,
    parseAccessibilityPreferences,
    serializeAccessibilityPreferences,
} from '@/lib/ui/accessibility-preferences';

// Ajustes de lectura/tacto en la propia app (prueba 50 años, 4/10): antes
// solo existían los del sistema operativo.
describe('preferencias de accesibilidad', () => {
    it('sin nada guardado o con basura, valores por defecto', () => {
        expect(parseAccessibilityPreferences(null).textSize).toBe('normal');
        expect(parseAccessibilityPreferences('{roto').contrast).toBe('auto');
        expect(parseAccessibilityPreferences('42').motion).toBe('auto');
    });

    it('acepta solo valores conocidos y descarta el resto', () => {
        const prefs = parseAccessibilityPreferences(
            JSON.stringify({ textSize: 'xlarge', contrast: 'more', motion: 'reduced', touch: 'comfortable' }),
        );
        expect(prefs).toEqual({ textSize: 'xlarge', contrast: 'more', motion: 'reduced', touch: 'comfortable' });
        expect(parseAccessibilityPreferences(JSON.stringify({ textSize: 'gigante' })).textSize).toBe('normal');
        expect(parseAccessibilityPreferences(serializeAccessibilityPreferences(prefs))).toEqual(prefs);
    });

    it('se aplica como data-* y el script temprano lee la misma clave', () => {
        const root = { dataset: {} as Record<string, string | undefined> };
        applyAccessibilityPreferences(
            { textSize: 'large', contrast: 'more', motion: 'reduced', touch: 'comfortable' },
            root,
        );
        expect(root.dataset).toEqual({
            textSize: 'large',
            contrast: 'more',
            motion: 'reduced',
            touch: 'comfortable',
        });
        expect(ACCESSIBILITY_EARLY_SCRIPT).toContain(ACCESSIBILITY_STORAGE_KEY);
    });

    it('globals.css traduce cada data-* y el suelo táctil con dedo es 48 px', () => {
        const css = readFileSync('app/globals.css', 'utf8');
        expect(css).toContain('html[data-text-size="large"]');
        expect(css).toContain('html[data-text-size="xlarge"]');
        expect(css).toContain('html[data-contrast="more"]');
        expect(css).toContain('html[data-motion="reduced"]');
        expect(css).toContain('html[data-touch="comfortable"]');
        expect(css).toContain('min-height: 48px');
        expect(css).toContain('min-width: 48px');
    });

    it('Ajustes muestra la sección y el layout aplica antes de pintar', () => {
        expect(readFileSync('app/(root)/settings/page.tsx', 'utf8')).toContain('AccessibilityForm');
        expect(readFileSync('app/layout.tsx', 'utf8')).toContain('ACCESSIBILITY_EARLY_SCRIPT');
    });
});
