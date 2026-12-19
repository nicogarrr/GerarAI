import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { NAV_SECTIONS } from '@/lib/constants';
import { DEFAULT_HOME_LAYOUT, visibleHomeBlocks } from '@/lib/home/home-layout';
import { negotiateLocale } from '@/lib/i18n/locale';

const src = (p: string) => readFileSync(p, 'utf8');

// P10 UX móvil: siete hubs colapsables, safe-area en todo lo fijo,
// interfaz en español por defecto, Inicio enfocado sin duplicar Cartera
// e Insider/Comunidad sin ruido secundario en la primera pantalla.
describe('P10 UX móvil', () => {
    it('siete hubs de primer nivel, acordeón de un solo hub abierto', () => {
        const hubs = NAV_SECTIONS.flatMap((section) => section.items);
        expect(hubs.map((hub) => hub.href)).toEqual([
            '/inicio', '/portfolio', '/discover', '/mercados',
            '/research', '/propicks/estrategias', '/comunidad',
        ]);
        for (const file of ['components/layout/Sidebar.tsx', 'components/NavItems.tsx']) {
            const code = src(file);
            expect(code).toContain('openHub === item.href');
            expect(code).toContain('aria-expanded={open}');
        }
    });

    it('todo elemento fijo suma safe-area (notch e indicador home)', () => {
        expect(src('components/pwa/InstallPromptBanner.tsx')).toContain('env(safe-area-inset-bottom)');
        expect(src('components/pwa/InstallPromptBanner.tsx')).toContain('env(safe-area-inset-left)');
        expect(src('components/search/CompareTray.tsx')).toContain('md:bottom-[calc(1.5rem+env(safe-area-inset-bottom))]');
        expect(src('components/GuidedTour.tsx')).toContain('left-[calc(0.75rem+env(safe-area-inset-left))]');
        expect(src('components/PublicMobileNav.tsx')).toContain('pb-[env(safe-area-inset-bottom)]');
    });

    it('barra inferior sin texto de 11px: 13px sin partir', () => {
        const bottomNav = src('components/layout/BottomNav.tsx');
        expect(bottomNav).not.toContain('text-[11px]');
        expect(bottomNav).toContain('whitespace-nowrap text-[0.8125rem]');
    });

    it('español por defecto aunque el navegador pida inglés', () => {
        expect(negotiateLocale(null, 'en-US,en;q=0.9')).toBe('es');
        expect(negotiateLocale('en', 'es-ES')).toBe('en');
    });

    it('Inicio por defecto enfocado; personalizar vive en Ajustes, no en Inicio', () => {
        expect(visibleHomeBlocks(DEFAULT_HOME_LAYOUT)).toEqual(['today', 'portfolio', 'alerts']);
        expect(src('components/PersonalizedOverview.tsx')).not.toContain('home.customize');
        expect(src('app/(root)/settings/perfil/page.tsx')).toContain('HomeCustomizeForm');
    });

    it('Insider y Comunidad: lo secundario plegado, identidad (username) visible', () => {
        expect(src('components/insider/InsiderOperationsView.tsx')).toContain('<details');
        const comunidad = src('app/(root)/comunidad/page.tsx');
        expect(comunidad.match(/<details/g)?.length).toBeGreaterThanOrEqual(2);
        expect(comunidad.indexOf('community-username-inline')).toBeLessThan(comunidad.indexOf('<CommunityHubJump'));
    });
});
