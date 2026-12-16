// @vitest-environment node
import { readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import { requiresSession } from '@/lib/auth/session-gate';
import { isKnownRoute, KNOWN_ROUTE_PATTERNS } from '@/lib/routing/known-routes';

/** Patrones reales de las page.tsx de app/, sin grupos de ruta (auth)/(public)/(root). */
function appPagePatterns(dir = 'app', segments: string[] = []): string[] {
    const patterns: string[] = [];
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
        if (entry.isDirectory()) {
            const next = entry.name.startsWith('(') && entry.name.endsWith(')')
                ? segments
                : [...segments, entry.name];
            patterns.push(...appPagePatterns(join(dir, entry.name), next));
        } else if (entry.name === 'page.tsx') {
            patterns.push(segments.length ? `/${segments.join('/')}` : '/');
        }
    }
    return patterns;
}

describe('registro de rutas conocidas (404 real, no 307 a sign-in)', () => {
    it('coincide exactamente con las páginas de app/: ni falta ni sobra ninguna', () => {
        expect([...KNOWN_ROUTE_PATTERNS].sort()).toEqual(appPagePatterns().sort());
    });

    it('una ruta inexistente no exige sesión: pasa al 404 de Next', () => {
        for (const path of ['/ruta-que-no-existe-xyz123', '/portfolio/no-existe', '/research/AAPL/no-existe', '/tesis', '/login-xyz']) {
            expect(isKnownRoute(path), path).toBe(false);
            expect(requiresSession(path), path).toBe(false);
        }
    });

    it('las rutas autenticadas conocidas siguen protegidas, también dinámicas', () => {
        for (const path of ['/inicio', '/portfolio', '/settings', '/research/AAPL', '/research/AAPL/tesis', '/deals/123', '/stocks/AAPL', '/screeners/abc']) {
            expect(isKnownRoute(path), path).toBe(true);
            expect(requiresSession(path), path).toBe(true);
        }
    });

    it('enlaces públicos con token (/t/ tesis, /l/ lista compartida) no exigen sesión', () => {
        expect(requiresSession('/t/gts_abc')).toBe(false);
        expect(requiresSession('/l/token-de-lista')).toBe(false);
        // Casi-coincidencias sin barra no son enlaces públicos: son 404.
        expect(requiresSession('/t')).toBe(false);
        expect(isKnownRoute('/t')).toBe(false);
        expect(requiresSession('/track-record')).toBe(true);
    });

    it('el ejemplo público no exige sesión ni abre Research privado', () => {
        expect(isKnownRoute('/ejemplo')).toBe(true);
        expect(requiresSession('/ejemplo')).toBe(false);
        expect(requiresSession('/research/MSFT')).toBe(true);
    });

    it('/developers es pública declarada y /screener/backtest exige sesión (G5)', () => {
        expect(isKnownRoute('/developers')).toBe(true);
        expect(requiresSession('/developers')).toBe(false);
        expect(isKnownRoute('/screener/backtest')).toBe(true);
        expect(requiresSession('/screener/backtest')).toBe(true);
    });

    it('la puerta pública de la comunidad no exige sesión; el hub sí', () => {
        expect(isKnownRoute('/comunidad-de-tesis')).toBe(true);
        expect(requiresSession('/comunidad-de-tesis')).toBe(false);
        expect(requiresSession('/comunidad')).toBe(true);
    });

    it('barra final: la misma decisión que sin ella', () => {
        expect(requiresSession('/portfolio/')).toBe(true);
        expect(requiresSession('/no-existe/')).toBe(false);
    });
});
