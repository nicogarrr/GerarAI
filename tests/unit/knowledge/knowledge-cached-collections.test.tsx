import { render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/knowledge', useRouter: () => ({ refresh: vi.fn() }) }));
const cache = vi.hoisted(() => ({ scope: null as import('@/lib/auth/private-view-cache').PrivateViewScope | null }));
vi.mock('@/components/PrivateViewCacheScope', () => ({ usePrivateViewCache: () => cache.scope }));

import { KnowledgeCachedView } from '@/components/knowledge/KnowledgeCachedView';
import { createPrivateViewScope } from '@/lib/auth/private-view-cache';
import { writeCachedKnowledgeLibrary } from '@/lib/knowledge/knowledge-cache';

beforeEach(() => {
    cache.scope = createPrivateViewScope('u1');
});

it('solo cuenta colecciones con documentos y pliega las vacías sin acciones de edición', async () => {
    writeCachedKnowledgeLibrary(cache.scope, 'u1', {
        collections: [
            { id: 10, name: 'Cartas de gestores', count: 3 },
            { id: 11, name: 'Vacía A', count: 0 },
            { id: 12, name: 'Vacía B', count: 0 },
        ],
        documents: [], documentOffset: 0, documentTotal: 3, proposedTotal: 0,
        principles: [], principleOffset: 0, principleTotal: 0, scope: 'tenant',
        fetchedAt: '2026-12-15T18:00:00.000Z',
    });
    render(<KnowledgeCachedView userId="u1" fallback={<p>Motor fuera de servicio</p>} />);
    const stats = await screen.findByRole('region', { name: 'Resumen de la biblioteca' });
    expect(within(stats).getByText('Colecciones').parentElement).toHaveTextContent('Colecciones1');
    // El pie reconcilia la cifra (1 con documentos) con el total guardado.
    expect(within(stats).getByText('3 en total · 2 vacías')).toBeInTheDocument();
    expect(screen.getByText('Cartas de gestores').closest('details')).toBeNull();
    const details = screen.getByText('Vacía A').closest('details');
    expect(details).not.toBeNull();
    expect(details?.open).toBe(false);
    expect(details?.querySelector('summary')).toHaveTextContent('2 colecciones vacías');
    expect(details).toContainElement(screen.getByText('Vacía B'));
    expect(details?.querySelector('a, button')).toBeNull();
});

it('la fila «Sin colección» cierra la suma contra el total de documentos', async () => {
    writeCachedKnowledgeLibrary(cache.scope, 'u1', {
        collections: [{ id: 10, name: 'Cartas de gestores', count: 3 }],
        documents: [], documentOffset: 0, documentTotal: 4, proposedTotal: 0,
        principles: [], principleOffset: 0, principleTotal: 0, scope: 'tenant',
        fetchedAt: '2026-12-17T09:00:00.000Z',
    });
    render(<KnowledgeCachedView userId="u1" fallback={<p>Motor fuera de servicio</p>} />);
    // 3 en colecciones + 1 sin colección = 4 documentos anunciados.
    expect(await screen.findByText('Sin colección')).toBeInTheDocument();
    expect(screen.getByText('· 1 documento')).toBeInTheDocument();
});
