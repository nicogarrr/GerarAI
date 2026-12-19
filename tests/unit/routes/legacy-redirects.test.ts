// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { legacyRedirect } from '@/lib/routing/legacy-redirects';

describe('legacyRedirect', () => {
    it('lleva los enlaces históricos del Cerebro a la ficha real', () => {
        // El Cerebro emitía nombres del motor como URL de fuente:
        // /companies/<ticker>, /investors/<slug> y /strategy-lab no son
        // rutas de página y devolvían 404.
        expect(legacyRedirect('/companies/AAPL')).toBe('/research/AAPL');
        expect(legacyRedirect('/companies/BRK.B')).toBe('/research/BRK.B');
        expect(legacyRedirect('/investors/warren-buffett')).toBe('/inversores/warren-buffett');
        expect(legacyRedirect('/strategy-lab')).toBe('/propicks/estrategias');
    });

    it('conserva las redirecciones exactas anteriores', () => {
        expect(legacyRedirect('/login')).toBe('/sign-in');
        // /ayuda tecleado en español daba 404; la ayuda vive en /help.
        expect(legacyRedirect('/ayuda')).toBe('/help');
        expect(legacyRedirect('/help')).toBeNull();
        expect(legacyRedirect('/stocks')).toBe('/screener');
        expect(legacyRedirect('/methodology')).toBe('/metodologia');
    });

    it('alias en español tecleados aterrizan en su página real', () => {
        expect(legacyRedirect('/cartera')).toBe('/portfolio');
        expect(legacyRedirect('/explorar')).toBe('/discover');
        expect(legacyRedirect('/laboratorio')).toBe('/portfolio/laboratorio');
        expect(legacyRedirect('/cartera/')).toBe('/portfolio');
        // Acceso y alertas en español también daban 404 (2026-12-16).
        expect(legacyRedirect('/registro')).toBe('/sign-up');
        expect(legacyRedirect('/entrar')).toBe('/sign-in');
        expect(legacyRedirect('/acceso')).toBe('/sign-in');
        expect(legacyRedirect('/alertas')).toBe('/alerts');
        expect(legacyRedirect('/alerts')).toBeNull();
        // Los destinos no se redirigen a sí mismos.
        expect(legacyRedirect('/portfolio')).toBeNull();
        expect(legacyRedirect('/discover')).toBeNull();
        expect(legacyRedirect('/portfolio/laboratorio')).toBeNull();
    });

    it('los alias en español conservan la query del destino', () => {
        expect(legacyRedirect('/laboratorio', '?empresa=MSFT')).toBe('/portfolio/laboratorio?empresa=MSFT');
        expect(legacyRedirect('/explorar', '?vista=subidas')).toBe('/discover?vista=subidas');
        expect(legacyRedirect('/cartera', '?tab=resumen')).toBe('/portfolio?tab=resumen');
        expect(legacyRedirect('/cartera', '')).toBe('/portfolio');
        expect(legacyRedirect('/cartera', '?')).toBe('/portfolio');
        expect(legacyRedirect('/alertas', '?vista=activas')).toBe('/alerts?vista=activas');
    });

    it.each([
        ['/ayuda', '?lang=en&junk=fixture', '/help?lang=en'],
        ['/methodology', '?lang=es', '/metodologia?lang=es'],
        ['/login', '?lang=en&next=%2Finicio', '/sign-in?lang=en'],
        ['/entrar', '?lang=es', '/sign-in?lang=es'],
        ['/acceso/', '?lang=en', '/sign-in?lang=en'],
        ['/register', '?lang=en', '/sign-up?lang=en'],
        ['/signup', '?lang=en', '/sign-up?lang=en'],
        ['/registro', '?lang=es', '/sign-up?lang=es'],
        ['/ayuda', '?lang=fr', '/help'],
    ])('el alias %s conserva solo la elección explícita de idioma (%s)', (alias, search, target) => {
        expect(legacyRedirect(alias, search)).toBe(target);
    });

    it('el resto de rutas históricas sigue descartando la query', () => {
        expect(legacyRedirect('/login', '?next=%2Finicio')).toBe('/sign-in');
        expect(legacyRedirect('/movers', '?vista=caidas')).toBe('/screener?vista=subidas');
    });

    it('las rutas previsibles de descubrimiento API/MCP aterrizan en la canónica, no en 404', () => {
        // Lo que un agente/directorio/persona prueba primero; antes todo
        // esto era 404 (HTML o el JSON viejo de la catch-all de /api).
        for (const alias of [
            '/openapi.json',
            '/api/openapi.json',
            '/api/v1/openapi',
            '/.well-known/openapi.json',
        ]) {
            expect(legacyRedirect(alias)).toBe('/api/v1/openapi.json?format=raw');
        }
        for (const alias of ['/api/docs', '/api-docs', '/docs', '/docs/api', '/swagger', '/redoc']) {
            expect(legacyRedirect(alias)).toBe('/developers');
        }
        expect(legacyRedirect('/.well-known/mcp')).toBe('/.well-known/mcp.json');
        // /mcp según método: navegador -> discovery, cliente MCP -> endpoint.
        expect(legacyRedirect('/mcp')).toBe('/.well-known/mcp.json');
        expect(legacyRedirect('/mcp', '', 'HEAD')).toBe('/.well-known/mcp.json');
        expect(legacyRedirect('/mcp', '', 'POST')).toBe('/api/mcp');
        expect(legacyRedirect('/mcp/', '', 'POST')).toBe('/api/mcp');
        // Las canónicas no se redirigen a sí mismas.
        expect(legacyRedirect('/developers')).toBeNull();
        expect(legacyRedirect('/api/mcp', '', 'POST')).toBeNull();
        expect(legacyRedirect('/.well-known/mcp.json')).toBeNull();
        expect(legacyRedirect('/api/v1/openapi.json')).toBeNull();
    });

    it('no redirige rutas reales ni segmentos inseguros', () => {
        expect(legacyRedirect('/research/AAPL')).toBeNull();
        expect(legacyRedirect('/inversores/warren-buffett')).toBeNull();
        expect(legacyRedirect('/companies')).toBeNull();
        expect(legacyRedirect('/companies/')).toBeNull();
        expect(legacyRedirect('/companies/AAPL/extra')).toBeNull();
        expect(legacyRedirect('/companies/..%2Fsettings')).toBeNull();
    });
});
