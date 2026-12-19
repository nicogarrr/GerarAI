import { prerender } from 'react-dom/static';
import { afterEach, describe, expect, it, vi } from 'vitest';

const request = vi.hoisted(() => ({ path: '/precios', cookieLocale: 'es' }));
vi.mock('next/headers', () => ({
    headers: async () => new Headers({ 'x-gerarai-requested-path': request.path }),
    cookies: async () => ({ get: (name: string) => name === 'gerarai_locale' ? { value: request.cookieLocale } : undefined }),
}));
vi.mock('@/components/layout/LocaleBoundaryLink', () => ({ LocaleBoundaryLink: 'a' }));
vi.mock('@/components/forms/AccessRequestForm', () => ({
    default: ({ defaultPlan }: { defaultPlan: string }) => <div data-selected-plan={defaultPlan} />,
}));

import PricingPage from '@/app/(public)/precios/page';

async function renderHtml(plan?: string) {
    const { prelude } = await prerender(await PricingPage({ searchParams: Promise.resolve({ plan }) }));
    return new Response(prelude).text();
}

afterEach(() => vi.unstubAllEnvs());

describe('/precios: navegación al alta durante la beta', () => {
    it.each([
        ['?lang=en', 'es', '?lang=en', '/demo?lang=en'],
        ['?lang=es', 'en', '?lang=es', '/ejemplo'],
        ['', 'es', '', '/ejemplo'],
    ] as const)('consulta %s, cookie %s, alta con sufijo %s', async (search, cookieLocale, suffix, demo) => {
        vi.stubEnv('PRICING_PAGE_ENABLED', '0');
        Object.assign(request, { path: `/precios${search}`, cookieLocale });
        const html = await renderHtml();
        expect(html).toContain(`href="/sign-up${suffix}"`);
        expect(html).toContain(`href="${demo}"`);
        expect(html).not.toContain('data-selected-plan=');
    });

    it('con el flag activo conserva el formulario y su plan preseleccionado', async () => {
        vi.stubEnv('PRICING_PAGE_ENABLED', '1');
        Object.assign(request, { path: '/precios?plan=pro', cookieLocale: 'es' });
        const html = await renderHtml('pro');
        expect(html).toContain('data-selected-plan="pro"');
        expect(html).toContain('href="?plan=pro#solicitar"');
        expect(html).not.toContain('href="/sign-up');
    });
});
