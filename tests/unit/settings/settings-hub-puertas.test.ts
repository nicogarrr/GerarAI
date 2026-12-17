import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/settings.json';
import es from '@/lib/i18n/messages/es/settings.json';

/**
 * Auditoría visual equipo 4: quien busca «cambiar contraseña», «exportar o
 * borrar mis datos» o «ayuda» entra por Ajustes y no encontraba puerta
 * (vivían en /security y /help sin tarjeta). La tarjeta fiscal decía solo
 * «Modelo 720» aunque la página también es para la renta.
 */
describe('hub de Ajustes: puertas a Seguridad y Ayuda', () => {
    const page = readFileSync('app/(root)/settings/page.tsx', 'utf8');

    it('el hub enlaza /security y /help con su tarjeta', () => {
        expect(page).toContain('href="/security"');
        expect(page).toContain("t('settings.pages.security.title')");
        expect(page).toContain('href="/help"');
        expect(page).toContain("t('settings.pages.help.title')");
    });

    it('la tarjeta de Seguridad nombra contraseña, 2FA, exportar y borrar en ambos idiomas', () => {
        expect(es.pages.security.description).toMatch(/Contraseña/);
        expect(es.pages.security.description).toMatch(/exportar una copia completa o borrar tu cuenta/);
        expect(en.pages.security.description).toMatch(/Password/);
        expect(en.pages.security.description).toMatch(/export a full copy or delete your account/);
    });

    it('sin amarillo grande y accesibilidad con una sola (i)', () => {
        expect(page).not.toContain('text-amber');
        expect(page).toContain("t('shell.accessibility.contrastHint')");
        expect(page).toContain('<InfoTip label={t(\'shell.accessibility.title\')}>');
    });

    it('la tarjeta fiscal ya no es solo «Modelo 720»: nombra fiscalidad y renta', () => {
        expect(es.pages.tax.title).toBe('Fiscalidad · Modelo 720');
        expect(es.pages.tax.description).toMatch(/renta \(IRPF\)/);
        expect(en.pages.tax.title).toBe('Tax · Form 720');
        expect(en.pages.tax.description).toMatch(/income tax \(IRPF\)/);
    });
});
