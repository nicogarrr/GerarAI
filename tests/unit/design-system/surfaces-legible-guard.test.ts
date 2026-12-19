/**
 * Ajustes + landing/precios + Ayuda sin texto pequeno inutil
 * (2026-12-12): cero `text-xs`, cero kickers en versalitas y los avisos
 * de honestidad (no es broker, IVA/no se cobra, descargo) en letra
 * grande junto a lo que aclaran, nunca en microcopy al pie.
 * No toca el patron de pestanas de Ayuda: eso es #8397.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
const src = (path: string) => readFileSync(join(ROOT, path), 'utf8');

const SURFACES = [
    'app/(root)/settings/page.tsx',
    'components/settings/SettingsNav.tsx',
    'components/settings/SettingsSection.tsx',
    'components/landing/PublicLanding.tsx',
    'app/(public)/precios/page.tsx',
    'components/help/HelpTabs.tsx',
];

describe('superficies legibles: ajustes, landing, precios, ayuda', () => {
    it.each(SURFACES)('%s: cero text-xs y cero versalitas decorativas', (path) => {
        const s = src(path);
        expect(s).not.toContain('text-xs');
        expect(s).not.toMatch(/text-\[(?:[0-9]|1[01])px\]/);
        expect(s).not.toContain('uppercase');
    });

    it('landing: «no es bróker» legible después de la captura, una sola vez', () => {
        const s = src('components/landing/PublicLanding.tsx');
        expect(s).toMatch(/text-base leading-relaxed text-ink-secondary">\s*<p>\{t\('landing\.hero\.productDisclaimer'\)\}/);
        expect(s.indexOf('landing.hero.productDisclaimer')).toBeGreaterThan(s.indexOf('</figure>'));
        expect(s.match(/landing\.hero\.productDisclaimer/g)).toHaveLength(1);
    });

    it('precios: IVA/no se cobra y descargo en letra grande, sin activar cobro', () => {
        const s = src('app/(public)/precios/page.tsx');
        expect(s).toContain('text-base font-semibold text-gray-100');
        expect(s).toContain("t('landing.precios.disclaimer')");
        expect(s).toContain('isPricingPageEnabled()');
    });

    it('ajustes: tarjeta con titulo grande, estado legible y affordance', () => {
        const s = src('app/(root)/settings/page.tsx');
        const card = s.slice(s.indexOf('function HubCard'), s.indexOf('export default async function SettingsPage'));
        expect(card).toContain('text-lg font-semibold text-ink-heading');
        expect(card).toContain('text-base leading-snug text-foreground');
        expect(card).toContain('aria-hidden="true"');
    });
});
