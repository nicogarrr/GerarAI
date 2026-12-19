import { existsSync, readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { isPublicCompanyNotFound, isUnlistedPublicCompanyPath, publicCompanyCanonicalRedirect } from '@/lib/public/public-companies';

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

    it('el 404 público renderiza su contenido, sin shell estático vacío', () => {
        // Retest 2026-12-15: /empresa/XXXX y /precios devolvían 404 sin
        // contenido en el HTML inicial. La ficha ya no se prerenderiza
        // (dynamicParams/generateStaticParams con layout dinámico dejaban
        // la carcasa vacía) y el límite (public)/not-found es un
        // componente explícito con el contenido, no un re-export.
        const empresa = readFileSync('app/(public)/empresa/[ticker]/page.tsx', 'utf8');
        expect(empresa).not.toContain('dynamicParams');
        expect(empresa).not.toContain('generateStaticParams');
        expect(empresa).toContain("export const dynamic = 'force-dynamic'");
        const notFound = readFileSync('app/(public)/not-found.tsx', 'utf8');
        expect(notFound).toContain('NotFoundContent');
        expect(notFound).not.toContain('export { default }');
        // /precios ya no es un 404: sin cobro activo sirve la beta gratuita.
        const precios = readFileSync('app/(public)/precios/page.tsx', 'utf8');
        expect(precios).not.toContain('notFound()');
        expect(precios).toContain('BetaPricingPage');
    });

    it('solo una ficha no curada pasa al 404 público, sin redirección canónica', () => {
        expect(publicCompanyCanonicalRedirect('/empresa/NOEXISTE123')).toBeNull();
        expect(publicCompanyCanonicalRedirect('/empresa')).toBeNull();
        expect(publicCompanyCanonicalRedirect('/empresa/MSFT/extra')).toBeNull();
        expect(publicCompanyCanonicalRedirect('/research/msft')).toBeNull();
        expect(isUnlistedPublicCompanyPath('/empresa/NOEXISTE123')).toBe(true);
        expect(isUnlistedPublicCompanyPath('/empresa/MSFT')).toBe(false);
        expect(isUnlistedPublicCompanyPath('/empresa/msft')).toBe(false);
        expect(isUnlistedPublicCompanyPath('/empresa')).toBe(false);
        expect(isUnlistedPublicCompanyPath('/empresa/MSFT/extra')).toBe(false);
        expect(isUnlistedPublicCompanyPath('/research/NOEXISTE123')).toBe(false);
        expect(isPublicCompanyNotFound('/404?context=empresa&lang=en')).toBe(true);
        expect(isPublicCompanyNotFound('/404?lang=en')).toBe(false);
        expect(isPublicCompanyNotFound('/research/NOEXISTE123?context=empresa')).toBe(false);
    });
});
