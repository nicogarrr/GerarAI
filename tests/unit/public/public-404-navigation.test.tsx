import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const request = vi.hoisted(() => ({ path: '/404', locale: 'es' as 'es' | 'en' }));
const readSession = vi.hoisted(() => vi.fn(async () => false));
vi.mock('next/headers', () => ({
    headers: async () => new Headers({ 'x-gerarai-requested-path': request.path }),
}));
vi.mock('@/lib/i18n/server', () => ({ getLocale: async () => request.locale, getT: async () => (key: string) => key }));
vi.mock('@/lib/i18n/metadata', () => ({ i18nPageTitle: vi.fn() }));
vi.mock('@/app/(root)/layout', () => ({ default: () => <nav aria-label="Private" /> }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn() }));
vi.mock('@/lib/anonymous-session', () => ({ readSessionWhenCookies: readSession }));
vi.mock('@/components/GerarAIWordmark', () => ({ GerarAIWordmark: () => null }));
vi.mock('@/components/errors/NotFoundMarker', () => ({ default: () => null }));

import NotFound from '@/app/not-found';
import NotFoundContent from '@/components/errors/NotFoundContent';

const destinations = ['/', '/metodologia', '/help'];

describe('salidas del 404 público', () => {
    beforeEach(() => readSession.mockClear());

    it.each([
        ['/404?context=empresa&lang=en', 'en', '?lang=en'],
        ['/404?context=empresa&lang=es', 'es', '?lang=es'],
        ['/pagina-que-no-existe?lang=en', 'en', '?lang=en'],
        ['/404?context=empresa', 'es', ''],
    ] as const)('los enlaces de recuperación conservan el idioma de %s', async (path, locale, suffix) => {
        Object.assign(request, { path, locale });
        render(await NotFoundContent());
        expect(within(screen.getByRole('main')).getAllByRole('link').map(link => link.getAttribute('href')))
            .toEqual(destinations.map(dest => `${dest}${suffix}`));
    });

    it('la cabecera del 404 de empresa permanece pública y sigue el idioma explícito', async () => {
        Object.assign(request, { path: '/404?context=empresa&lang=en', locale: 'en' });
        // Comprobamos la cabecera SSR sin ejecutar el hijo servidor asíncrono en jsdom.
        const element = await NotFound();
        render(element.props.children[0]);
        const nav = within(screen.getByRole('navigation'));
        expect(nav.getAllByRole('link').map(link => link.getAttribute('href'))).toEqual(destinations.map(dest => `${dest}?lang=en`));
        expect(screen.getByRole('link', { name: 'errors.notFound.wordmarkAria' })).toHaveAttribute('href', '/?lang=en');
        expect(readSession).not.toHaveBeenCalled();
    });
});
