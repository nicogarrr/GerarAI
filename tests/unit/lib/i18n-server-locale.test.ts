// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * getLocale: `?lang=es|en` da continuidad pública al idioma por navegación
 * (QA 2026-12-16) sin escribir cookie; manda sobre ella en la petición y
 * no aplica a rutas autenticadas. Las rutas fijas (/en, /demo) son inglés
 * siempre y el defecto sigue siendo español.
 */

const jar = vi.hoisted(() => ({ locale: undefined as string | undefined, requestedPath: '/precios' }));
vi.mock('next/headers', () => ({
    cookies: async () => ({
        get: (name: string) => (name === 'gerarai_locale' && jar.locale ? { value: jar.locale } : undefined),
    }),
    headers: async () => new Headers({ 'x-gerarai-requested-path': jar.requestedPath }),
}));

import { getLocale } from '@/lib/i18n/server';
import { publicNavHref } from '@/lib/public/public-pages';

beforeEach(() => {
    jar.locale = undefined;
    jar.requestedPath = '/precios';
});

describe('getLocale · ?lang= público (QA 2026-12-16)', () => {
    it('sin cookie, ?lang=en pinta la página pública neutra en inglés', async () => {
        jar.requestedPath = '/precios?lang=en';
        expect(await getLocale()).toBe('en');
    });

    it('?lang= manda sobre una cookie explícita distinta en esa petición', async () => {
        jar.locale = 'es';
        jar.requestedPath = '/metodologia?lang=en';
        expect(await getLocale()).toBe('en');
        jar.locale = 'en';
        jar.requestedPath = '/precios?lang=es';
        expect(await getLocale()).toBe('es');
    });

    it('no aplica a rutas autenticadas: /inicio?lang=en sigue el defecto', async () => {
        jar.requestedPath = '/inicio?lang=en';
        expect(await getLocale()).toBe('es');
    });

    it('valor inválido ignorado, sin cookie manda el defecto español', async () => {
        jar.requestedPath = '/precios?lang=fr';
        expect(await getLocale()).toBe('es');
        jar.requestedPath = '/precios';
        expect(await getLocale()).toBe('es');
    });

    it('las rutas fijas siguen siendo inglés aunque pidan ?lang=es', async () => {
        jar.requestedPath = '/demo?lang=es';
        expect(await getLocale()).toBe('en');
    });
});

describe('publicNavHref', () => {
    it('conserva el inglés por navegación y deja limpio el español', () => {
        expect(publicNavHref('/precios', 'en')).toBe('/precios?lang=en');
        expect(publicNavHref('/precios', 'es')).toBe('/precios');
        expect(publicNavHref('/sign-in', 'es', '/?lang=es&view=plain')).toBe('/sign-in?lang=es');
        expect(publicNavHref('/sign-in', 'en', '/en?lang=es')).toBe('/sign-in?lang=en');
        expect(publicNavHref('/sign-up?next=%2Fportfolio%3Ftab%3Dpositions', 'en'))
            .toBe('/sign-up?next=%2Fportfolio%3Ftab%3Dpositions&lang=en');
        expect(publicNavHref('/sign-up?invitacion=1&lang=es#form', 'en'))
            .toBe('/sign-up?invitacion=1&lang=en#form');
        expect(publicNavHref('/sign-up?invitacion=1#form', 'es')).toBe('/sign-up?invitacion=1#form');
    });
});
