/**
 * Guard «limpio» (Nicolás, 2026-12-19, con capturas): los controles que
 * cambian la app viven solo en Ajustes. Fuera de pantallas y menú:
 * nivel de detalle, tamaño de letra, Personalizar Inicio, modo
 * privacidad, «Ayuda · Empieza aquí» en el menú y la barra de
 * pestañas/listas sobre cada pantalla.
 *
 * Excepciones vivas a propósito: onboarding de primera entrada
 * (FirstRunGuide y «Primeros pasos» sin nivel elegido) y portada pública
 * sin cuenta (PublicReadingPrefs), donde no hay Ajustes al que ir.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/limpio-config-ajustes-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const src = (path: string) => readFileSync(path, 'utf8');

const SHELL_Y_PANTALLAS = [
    'components/Header.tsx',
    'components/layout/Sidebar.tsx',
    'components/NavItems.tsx',
    'components/MobileNavDrawer.tsx',
    'components/UserDropdownMenu.tsx',
    'components/PersonalizedOverview.tsx',
    'components/portfolio/PortfolioTabs.tsx',
    'components/research/CompanyTechnicalChart.tsx',
    'app/(root)/layout.tsx',
    'app/(root)/inicio/page.tsx',
    'app/(root)/portfolio/intelligence/page.tsx',
    'app/(root)/portfolio/laboratorio/page.tsx',
    'app/(root)/portfolio/stress/page.tsx',
];

describe('limpio: configuración solo en Ajustes', () => {
    it('sin acceso a nivel/letra fuera de Ajustes', () => {
        for (const file of SHELL_Y_PANTALLAS) {
            const code = src(file);
            assert.ok(!code.includes('settings/perfil#nivel'), `${file} enlaza al nivel fuera de Ajustes`);
            assert.ok(!code.includes('settings/perfil#letra'), `${file} enlaza a la letra fuera de Ajustes`);
            assert.ok(!code.includes('ExperienceLevelLink'), `${file} pinta el nivel en pantalla`);
            assert.ok(!code.includes('HeaderExperienceLevel'), `${file} pinta el nivel en cabecera`);
        }
        const exp = src('components/ui/experience-mode.tsx');
        assert.ok(!exp.includes('experience-level-link') && !exp.includes('header-experience-level'));
    });

    it('sin «Ayuda · Empieza aquí» en el menú; Ayuda vive en Ajustes', () => {
        for (const file of ['components/layout/Sidebar.tsx', 'components/NavItems.tsx', 'components/MobileNavDrawer.tsx', 'components/UserDropdownMenu.tsx']) {
            assert.ok(!src(file).includes('ayudaStart'), `${file} sigue con Ayuda en el menú`);
            assert.ok(!src(file).includes('href="/help"'), `${file} enlaza a Ayuda desde el menú`);
        }
        assert.ok(src('app/(root)/settings/page.tsx').includes('href="/help"'), 'la tarjeta de Ayuda sigue en Ajustes');
    });

    it('Personalizar Inicio y privacidad solo en Ajustes > Perfil', () => {
        assert.ok(!src('components/PersonalizedOverview.tsx').includes('home.customize'));
        assert.ok(!src('components/UserDropdownMenu.tsx').includes('privacyMode'));
        const perfil = src('app/(root)/settings/perfil/page.tsx');
        for (const piece of ['HomeCustomizeForm', 'PrivacyModeForm', 'ExperienceModeForm', 'TextSizeForm']) {
            assert.ok(perfil.includes(piece), `Ajustes > Perfil monta ${piece}`);
        }
    });

    it('sin barra de pestañas/listas sobre cada pantalla', () => {
        assert.ok(!src('app/(root)/layout.tsx').includes('OpenStockTabs'));
        assert.ok(!existsSync('components/workspace/OpenStockTabs.tsx'));
        assert.ok(!existsSync('lib/pestanas-acciones-listas.ts'));
    });

    it('Inicio sin barra de vistas guardadas duplicada', () => {
        assert.ok(!src('app/(root)/inicio/page.tsx').includes('SavedViewsBar'));
    });
});
