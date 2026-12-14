import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: 'es' }) }), headers: async () => new Headers() }));
vi.mock('@/components/discover/DiscoverMarketBlock', () => ({ default: () => <div>bloque-mercado</div> }));
vi.mock('@/components/discover/DiscoverIdeasBlock', () => ({ default: () => <div>bloque-ideas</div> }));
vi.mock('@/components/discover/DiscoverRecommendations', () => ({ default: () => <div>bloque-recomendaciones</div> }));

import Discover from '@/app/(root)/discover/page';
import esDiscover from '@/lib/i18n/messages/es/discover.json';

describe('/discover: bloques de datos encima, herramientas debajo', () => {
    // #7305 movio DiscoverWeekBlock a inicio; /discover se queda con mercado e ideas.
    it('mantiene las secciones y el catálogo de herramientas', async () => {
        render(await Discover());

        expect(screen.getByText('bloque-recomendaciones')).toBeTruthy();
        expect(screen.getByText('bloque-mercado')).toBeTruthy();
        expect(screen.getByText('bloque-ideas')).toBeTruthy();
        expect(screen.getByRole('heading', { name: esDiscover.tools.title })).toBeTruthy();
    });

    it('el orden del DOM deja las herramientas después de los bloques', async () => {
        const { container } = render(await Discover());
        const html = container.innerHTML;
        const tools = html.indexOf(esDiscover.tools.title);
        expect(tools).toBeGreaterThan(html.indexOf('bloque-recomendaciones'));
        expect(tools).toBeGreaterThan(html.indexOf('bloque-mercado'));
        expect(tools).toBeGreaterThan(html.indexOf('bloque-ideas'));
    });
});
