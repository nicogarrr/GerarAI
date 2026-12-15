import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { PRIVACY_DEFAULTS, isPrivateByDefault } from '@/lib/privacy/defaults';

describe('privado por defecto', () => {
    it('perfil, cartera y comunidad nacen cerrados', () => {
        expect(PRIVACY_DEFAULTS.profile).toBe('private');
        expect(PRIVACY_DEFAULTS.portfolio).toBe('private');
        expect(PRIVACY_DEFAULTS.community).toBe('opt-in');
        expect(PRIVACY_DEFAULTS.sharedListVisibility).toBe('link');
        for (const surface of Object.keys(PRIVACY_DEFAULTS) as Array<keyof typeof PRIVACY_DEFAULTS>) {
            expect(isPrivateByDefault(surface)).toBe(true);
        }
    });

    it('las listas compartidas nacen con enlace, no en Comunidad', () => {
        const panel = readFileSync(join(process.cwd(), 'components/research/SharedListsPanel.tsx'), 'utf8');
        expect(panel).toContain("useState<'link' | 'community'>('link')");
    });
});

describe('perfil inversor opt-in', () => {
    it('los interruptores del panel nacen apagados', () => {
        const panel = readFileSync(
            join(process.cwd(), 'components/research/InvestorProfilePanel.tsx'), 'utf8');
        expect(panel).toContain('useState(false)');
        expect(panel).not.toContain('profile_public: true');
        expect(panel).not.toContain('portfolio_public: true');
    });
});
