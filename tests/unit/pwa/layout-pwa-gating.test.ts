import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// app/layout.tsx es un server component sin test de render: se fija por texto
// que ServiceWorkerRegister e InstallPromptBanner solo se montan en
// producción (en dev las cachés del SW estorban al hot-reload).
describe('app/layout.tsx monta la PWA solo en producción', () => {
    const src = readFileSync('app/layout.tsx', 'utf8');
    const productionBranches = () => [...src.matchAll(/\{process\.env\.NODE_ENV === 'production' \?([\s\S]*?): null\}/g)];

    it.each(['ServiceWorkerRegister', 'InstallPromptBanner'])('%s solo se monta dentro de un gate de producción', (name) => {
        const tag = `<${name} />`;
        expect(productionBranches().filter(([, body]) => body.includes(tag))).toHaveLength(1);
        expect(src.split(tag)).toHaveLength(2);
    });

    it('la tarjeta móvil va después del contenido y solo se fija en escritorio', () => {
        const page = src.indexOf('{children}');
        const banner = src.indexOf('<InstallPromptBanner />');
        expect(page).toBeGreaterThan(-1);
        expect(banner).toBeGreaterThan(page);
        const component = readFileSync('components/pwa/InstallPromptBanner.tsx', 'utf8');
        const layout = component.match(/data-pwa-install-banner[\s\S]*?className="([^"]+)"/)?.[1]?.split(/\s+/);
        expect(layout).toContain('mb-[var(--bottom-nav-clearance)]');
        expect(layout).not.toContain('fixed');
        expect(layout).not.toContain('sticky');
        expect(layout).toContain('md:fixed');
    });
});
