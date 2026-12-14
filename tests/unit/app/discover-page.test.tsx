import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: 'es' }) }), headers: async () => new Headers() }));
vi.mock('@/components/discover/DiscoverMarketBlock', () => ({ default: () => <div>bloque-mercado</div> }));
vi.mock('@/components/discover/DiscoverRecommendations', () => ({ default: () => <div>bloque-recomendaciones</div> }));

import Discover from '@/app/(root)/discover/page';
import esDiscover from '@/lib/i18n/messages/es/discover.json';

describe('/discover: bloques de datos encima, herramientas debajo', () => {
    // Una sola selección ProPicks (la del mismo run/corte que /propicks):
    // el bloque «Ideas» del contrato unificado leía otro corte y otra
    // elegibilidad y contradecía al Top 5 en la misma pantalla.
    it('mantiene las secciones y el catálogo de herramientas', async () => {
        render(await Discover());

        expect(screen.getByText('bloque-recomendaciones')).toBeTruthy();
        expect(screen.getByText('bloque-mercado')).toBeTruthy();
        expect(screen.queryByText('bloque-ideas')).toBeNull();
        expect(screen.getByRole('heading', { name: esDiscover.tools.title })).toBeTruthy();
    });

    it('el orden del DOM deja las herramientas después de los bloques', async () => {
        const { container } = render(await Discover());
        const html = container.innerHTML;
        const tools = html.indexOf(esDiscover.tools.title);
        expect(tools).toBeGreaterThan(html.indexOf('bloque-recomendaciones'));
        expect(tools).toBeGreaterThan(html.indexOf('bloque-mercado'));
    });
});
