import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { translateMessage } from '@/lib/i18n/translate';
import en from '@/lib/i18n/messages/en/research.json';
import es from '@/lib/i18n/messages/es/research.json';

// La insignia de tesis compartida (#6208) se pinta solo con shared=true y
// existe en los dos idiomas: sin la clave, el usuario veria la clave cruda.
describe('insignia de tesis compartida', () => {
    it('tiene texto propio en español e inglés', () => {
        expect((es as unknown as Record<string, string>).fichaSharedThesis).toBe('Compartida');
        expect((en as unknown as Record<string, string>).fichaSharedThesis).toBe('Shared');
    });

    it('el inglés compacto la incluye', () => {
        // «Shared» en otra posición no basta: comprobar la clave expandida.
        expect(translateMessage('en', 'research.fichaSharedThesis')).toBe('Shared');
    });

    it('la ficha solo la pinta con shared=true y oculta aprobar/rechazar', () => {
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        expect(page).toContain("overviewThesis.thesis.shared ? <Badge variant=\"outline\">{t('research.fichaSharedThesis')}</Badge> : null");
        expect(page).toMatch(/data\.thesis\?\.shared \? null : \(\s*<ThesisApproveButton\b/);
    });
});
