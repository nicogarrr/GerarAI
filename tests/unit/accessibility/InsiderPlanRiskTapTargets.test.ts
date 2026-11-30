/**
 * Auditoría móvil 18-nov-2026 (prod, viewport 390 px): objetivos táctiles por
 * debajo del suelo de la casa (32 px en listas densas, 44 px en controles).
 *
 * - /insider: 128 chips de ticker de PoliticianCard a 24 px y 10 enlaces de
 *   ticker de InsiderOperationsView a 24 px.
 * - /plan: enlaces de ticker de ContributionSplitCard a 16 px.
 * - /risk: enlaces de ticker de positionLink a 18 px y enlace inline
 *   «Inteligencia de cartera» a 16 px.
 * - /security: enlace «restablecer contraseña» a 16 px.
 *
 * Patrones de la casa: min-h-8 (32 px) en chips de listas densas con wrap, y
 * expansión de área con before:-inset-* en enlaces inline (no cambia el
 * layout, igual que en DcaLevelBadge y NewsSection).
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');

function src(path: string): string {
    return readFileSync(join(ROOT, path), 'utf8');
}

describe('objetivos táctiles móviles: insider, plan, risk y security', () => {
    it('los chips de ticker de PoliticianCard van a 44×44 en móvil y densos en escritorio', () => {
        // Auditoría 375px en prod (29-nov-2026): 32 px de alto; y el auditor
        // midió chips cortos («V 2») a 33.86 px de ancho. Móvil 44×44 reales
        // (min-h-11 min-w-11 centrado), escritorio denso (sm:min-h-8 sm:min-w-0).
        const s = src('components/research/PoliticianCard.tsx');
        expect(s).toContain('inline-flex min-h-11 min-w-11 items-center justify-center rounded border border-gray-800 px-2 py-0.5 text-xs text-gray-200 hover:border-teal-700 sm:min-h-8 sm:min-w-0');
    });

    it('el ticker de InsiderOperationsView va a 44×44 reales en móvil (41×40 medidos en prod, 29-nov)', () => {
        const s = src('components/insider/InsiderOperationsView.tsx');
        const link = s.match(/<Link[\s\S]*?company\.ticker[\s\S]*?<\/Link>/)?.[0] ?? '';
        expect(link).toContain('max-sm:min-h-11');
        expect(link).toContain('max-sm:min-w-11');
        expect(link).toContain('max-sm:before:content-none');
        // Escritorio conserva el pseudo-inset y el ritmo denso.
        expect(link).toContain('before:-inset-y-2');
    });

    it('los tickers de ContributionSplitCard van a 44×44 reales en móvil (42×32 medidos en prod, 29-nov)', () => {
        const s = src('components/plan/ContributionSplitCard.tsx');
        const link = s.match(/<Link[\s\S]*?row\.ticker[\s\S]*?<\/Link>/)?.[0] ?? '';
        expect(link).toContain('max-sm:min-h-11');
        expect(link).toContain('max-sm:min-w-11');
        expect(link).toContain('max-sm:before:content-none');
    });

    it('los tickers de risk (positionLink) expanden su área', () => {
        const s = src('components/risk/RiskDashboardView.tsx');
        const fn = s.match(/function positionLink[\s\S]*?\n}/)?.[0] ?? '';
        expect(fn).toContain('before:absolute');
        expect(fn).toContain('before:-inset-y-2');
    });

    it('el enlace inline a Inteligencia de cartera en /risk es una caja atómica de 44 px, sin pseudo', () => {
        // Auditoría 375px (30-nov-2026, prod): el inline partía en dos
        // líneas (103,38x16 y 50,48x16) y el ::before solo cubría el
        // primer fragmento. Caja inline-flex min-h-11 atómica, sin pseudo.
        const s = src('app/(root)/risk/page.tsx');
        const link = s.match(/<Link[^>]*portfolio\/intelligence[^>]*>/)?.[0] ?? '';
        expect(link).toContain('inline-flex min-h-11 items-center');
        expect(link).not.toContain('before:');
    });

    it('el enlace «restablecer contraseña» de /security es una caja atómica de 44 px, sin pseudo', () => {
        // Auditoría 375px (30-nov-2026, prod): el inline partía en dos
        // líneas (78,89x16 y 78,33x16) y el ::before solo cubría el
        // primer fragmento. Caja inline-flex min-h-11 atómica, sin pseudo.
        const s = src('app/(root)/security/page.tsx');
        const link = s.match(/<Link[^>]*forgot-password[^>]*>/)?.[0] ?? '';
        expect(link).toContain('inline-flex min-h-11 items-center');
        expect(link).not.toContain('before:');
    });
});
