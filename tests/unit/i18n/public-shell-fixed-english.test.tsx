import { describe, expect, it, vi } from 'vitest';
import { prerender } from 'react-dom/static';

vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => ({ value: 'es' }) }),
    headers: async () => new Headers({ 'x-gerarai-requested-path': '/en' }),
}));
vi.mock('@/lib/auth/public-session', () => ({ isPublicSignedIn: async () => false }));
vi.mock('@/lib/public-fonts', () => ({ publicSans: { className: '', variable: '' } }));
vi.mock('@/lib/public-fonts-editorial', () => ({ publicEditorial: { className: '', variable: '' } }));

import Layout from '@/app/(public)/layout';

describe('shell público en ruta de idioma fijo inglés', () => {
    it('/en con cookie en español pinta cabecera y pie en inglés', async () => {
        const { prelude } = await prerender(await Layout({ children: <main id="content" /> }));
        const html = await new Response(prelude).text();
        expect(html).toContain('>Pricing<');
        expect(html).not.toContain('>Precios<');
        expect(html).toContain('>Privacy<');
        expect(html).not.toContain('>Privacidad<');
        expect(html).toContain('>Skip to content<');
    });
});
