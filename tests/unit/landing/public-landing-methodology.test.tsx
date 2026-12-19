import { render, screen, within } from '@testing-library/react';
import { Children, isValidElement } from 'react';
import { describe, expect, it, vi } from 'vitest';

const request = vi.hoisted(() => ({ path: '/', localeCookie: null as 'es' | 'en' | null }));
vi.mock('next/headers', () => ({
    headers: async () => ({ get: (name: string) => name === 'x-gerarai-requested-path' ? request.path : null }),
    cookies: async () => ({
        get: (name: string) => name === 'gerarai_locale' && request.localeCookie ? { value: request.localeCookie } : undefined,
    }),
}));
vi.mock('@/lib/auth/public-session', () => ({ getPublicSession: async () => null }));
vi.mock('@/lib/config/product', () => ({ isPublicSignUpOpen: () => false }));
vi.mock('@/components/landing/LandingMockup', () => ({ default: () => null }));
vi.mock('@/components/landing/LandingResearchPreview', () => ({ default: () => null }));
vi.mock('@/components/landing/LandingGlass', () => ({ LandingGlassCard: 'div', LandingGlassButton: 'div' }));
vi.mock('@/lib/public-fonts-editorial-italic', () => ({ publicEditorialItalic: { variable: '', className: '' } }));

import LandingPage from '@/app/(public)/page';
import PublicLanding from '@/components/landing/PublicLanding';

describe('salidas a Metodología desde la portada pública', () => {
    it.each([
        ['/?lang=en', 'es', '?lang=en'],
        ['/', 'en', '?lang=en'],
        ['/?lang=es', 'en', '?lang=es'],
        ['/', null, ''],
    ] as const)('conserva el idioma de %s (%s) en los tres enlaces', async (path, localeCookie, suffix) => {
        Object.assign(request, { path, localeCookie });
        const route = await LandingPage();
        const landing = Children.toArray(route.props.children).find((child) => isValidElement(child) && child.type === PublicLanding);
        if (!isValidElement<Parameters<typeof PublicLanding>[0]>(landing)) throw new Error('Portada ausente');
        render(await PublicLanding(landing.props));
        const links = within(screen.getByRole('main')).getAllByRole('link')
            .map((link) => link.getAttribute('href'))
            .filter((href) => href?.split('?')[0] === '/metodologia');
        expect(links).toEqual(Array(3).fill(`/metodologia${suffix}`));
    });
});
