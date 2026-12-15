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

    it('no redirige rutas reales ni segmentos inseguros', () => {
        expect(legacyRedirect('/research/AAPL')).toBeNull();
        expect(legacyRedirect('/inversores/warren-buffett')).toBeNull();
        expect(legacyRedirect('/companies')).toBeNull();
        expect(legacyRedirect('/companies/')).toBeNull();
        expect(legacyRedirect('/companies/AAPL/extra')).toBeNull();
        expect(legacyRedirect('/companies/..%2Fsettings')).toBeNull();
    });
});
