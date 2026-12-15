import { existsSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { publicCompanyCanonicalRedirect } from '@/lib/public/public-companies';

// Retest cualitativo sin sesión (2026-12-15, producción 492d60f6):
// /empresa/NOEXISTE123 y /t/<token-malo> respondían 200 con la página de
// «no encontrada» (soft-404) y /precios llegaba sin contenido en el HTML
// inicial. Causa: app/(public)/loading.tsx abría una frontera de carga
// para todo el árbol público; la carcasa (layout + esqueleto) salía con
// 200 antes de que la página resolviera notFound()/redirect(), y Next
// degradaba el estado a contenido cliente. El layout público ya espera
// sesión e i18n antes de pintar, así que el esqueleto solo tapaba el
// render de páginas casi estáticas a cambio de romper los códigos de
// estado. /estado conserva su propio loading.tsx (comprueba componentes
// en vivo); el resto de públicas responde con su estado real.
describe('públicas: códigos de estado reales, sin soft-404', () => {
    it('no hay frontera de carga sobre todo el árbol público', () => {
        expect(existsSync('app/(public)/loading.tsx')).toBe(false);
    });

    it('/estado mantiene su esqueleto propio', () => {
        expect(existsSync('app/(public)/estado/loading.tsx')).toBe(true);
    });

    it('la ficha pública redirige a la URL canónica en mayúsculas', () => {
        expect(publicCompanyCanonicalRedirect('/empresa/msft')).toBe('/empresa/MSFT');
        expect(publicCompanyCanonicalRedirect('/empresa/MsFt')).toBe('/empresa/MSFT');
        expect(publicCompanyCanonicalRedirect('/empresa/MSFT')).toBeNull();
    });

    it('un ticker no curado no redirige: su 404 lo decide la página', () => {
        expect(publicCompanyCanonicalRedirect('/empresa/NOEXISTE123')).toBeNull();
        expect(publicCompanyCanonicalRedirect('/empresa')).toBeNull();
        expect(publicCompanyCanonicalRedirect('/empresa/MSFT/extra')).toBeNull();
        expect(publicCompanyCanonicalRedirect('/research/msft')).toBeNull();
    });
});
