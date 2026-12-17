import { describe, expect, it } from 'vitest';

import robots from '../../../app/robots';
import sitemap from '../../../app/sitemap';
import { siteUrl } from '@/lib/config/site';
import { createTranslator } from '@/lib/i18n/translate';
import {
    INDEXABLE_PUBLIC_ROUTES,
    publicPageMetadata,
    resolvePublicCta,
    showPublicFooterDisclaimer,
} from '@/lib/public/public-pages';

describe('páginas públicas: SEO coherente', () => {
    it('el sitemap anuncia todas las rutas que declaran index', () => {
        const urls = sitemap().map((e) => e.url.replace(siteUrl(), ''));
        for (const route of INDEXABLE_PUBLIC_ROUTES) {
            expect(urls).toContain(route.path);
        }
        // /ejemplo y /estado eran indexables sin estar anunciadas.
        expect(urls).toContain('/ejemplo');
        expect(urls).toContain('/estado');
        // Retest 2026-12-15: el sitemap no anunciaba /developers y
        // /precios (beta gratuita) solo entraba con el cobro encendido.
        expect(urls).toContain('/developers');
        expect(urls).toContain('/precios');
        // Puerta pública de la comunidad (normas y conteos agregados).
        expect(urls).toContain('/comunidad-de-tesis');
    });

    it('robots permite las públicas indexables y bloquea privadas y tokens', () => {
        const rules = robots().rules;
        const rule = Array.isArray(rules) ? rules[0] : rules;
        for (const route of INDEXABLE_PUBLIC_ROUTES) {
            expect(rule?.allow).toContain(route.path);
        }
        expect(rule?.allow).toContain('/precios');
        expect(rule?.allow).toContain('/developers');
        for (const privada of [
            '/inicio', '/comunidad', '/mercados', '/recomendaciones',
            '/search', '/inversores', '/l/', '/t/', '/sign-up',
        ]) {
            expect(rule?.disallow).toContain(privada);
        }
    });

    it('la tarjeta social es la de la página, no la genérica de la portada', () => {
        const meta = publicPageMetadata({
            title: 'Metodología',
            description: 'Fuentes y motores',
            path: '/metodologia',
            locale: 'es',
        });
        expect(meta.alternates?.canonical).toBe('/metodologia');
        expect(meta.robots).toEqual({ index: true, follow: true });
        const og = meta.openGraph as { url?: string; title?: string };
        expect(og.url).toBe('/metodologia');
        expect(og.title).toBe('Metodología | GerarAI');
        const tw = meta.twitter as { title?: string; card?: string };
        expect(tw.title).toBe('Metodología | GerarAI');
        expect(tw.card).toBe('summary_large_image');
    });

    it('la versión inglesa se canonicaliza a sí misma con hreflang cruzado', () => {
        const en = publicPageMetadata({
            title: 'Methodology',
            description: 'Sources and engines',
            path: '/metodologia',
            locale: 'en',
        });
        expect(en.alternates?.canonical).toBe('/metodologia?lang=en');
        expect(en.alternates?.languages).toEqual({
            es: '/metodologia',
            en: '/metodologia?lang=en',
            'x-default': '/metodologia',
        });
        const es = publicPageMetadata({
            title: 'Metodología',
            description: 'Fuentes y motores',
            path: '/metodologia',
            locale: 'es',
        });
        expect(es.alternates?.languages).toEqual(en.alternates?.languages);
    });

    it('las rutas inglesas fijas son el canónico inglés de su pareja', () => {
        const demoEn = publicPageMetadata({
            title: 'Demo',
            description: 'Demo',
            path: '/ejemplo',
            locale: 'en',
        });
        expect(demoEn.alternates?.canonical).toBe('/demo');
        const demo = publicPageMetadata({
            title: 'Demo',
            description: 'Demo',
            path: '/demo',
            locale: 'en',
        });
        expect(demo.alternates?.canonical).toBe('/demo');
        expect(demo.alternates?.languages).toEqual({
            es: '/ejemplo',
            en: '/demo',
            'x-default': '/ejemplo',
        });
    });

    it('una página legal sigue noindex con su propia tarjeta', () => {
        const meta = publicPageMetadata({
            title: 'Privacidad',
            description: 'Tratamiento de datos',
            path: '/privacidad',
            locale: 'en',
            indexable: false,
        });
        expect(meta.robots).toEqual({ index: false, follow: false });
        const og = meta.openGraph as { locale?: string };
        expect(og.locale).toBe('en_US');
    });
});

describe('páginas públicas: CTA y aviso único', () => {
    it('con sesión el CTA lleva al panel, nunca a crear cuenta', () => {
        expect(resolvePublicCta({ signedIn: true, signUpOpen: true }))
            .toEqual({ href: '/inicio', labelKey: 'landing.header.dashboard' });
        expect(resolvePublicCta({ signedIn: true, signUpOpen: false }).href)
            .toBe('/inicio');
    });

    it('sin sesión distingue alta abierta de aprobación manual', () => {
        expect(resolvePublicCta({ signedIn: false, signUpOpen: true }))
            .toEqual({ href: '/sign-up', labelKey: 'landing.hero.ctaStart' });
        expect(resolvePublicCta({ signedIn: false, signUpOpen: false }))
            .toEqual({ href: '/sign-up', labelKey: 'landing.hero.ctaAccess' });
    });

    it('el aviso del pie no se repite donde ya va junto al CTA', () => {
        expect(showPublicFooterDisclaimer('/')).toBe(false);
        expect(showPublicFooterDisclaimer('/ejemplo')).toBe(false);
        expect(showPublicFooterDisclaimer('/precios?plan=pro')).toBe(false);
        expect(showPublicFooterDisclaimer('/metodologia')).toBe(true);
        expect(showPublicFooterDisclaimer('/help')).toBe(true);
        expect(showPublicFooterDisclaimer('/privacidad')).toBe(true);
        expect(showPublicFooterDisclaimer('')).toBe(true);
    });
});


describe('páginas públicas: autenticación de la API', () => {
    it('en español enumera las dos formas de autenticación con las dos cabeceras alternativas', () => {
        const auth = createTranslator('es')('settings.developers.authText');
        expect(auth).toMatch(/como Bearer \S+ o en la cabecera X-API-Key/);
    });
});
