import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * Página pública /l/[token]: un token sin lista (revocado, inventado o de
 * backend caído) muestra el aviso honesto sin lista; una lista vigente pinta
 * su título, autor, tipo y sus símbolos enlazados a la ficha, con peso solo
 * cuando existe. Los metadatos nunca dejan indexar el contenido compartido.
 */
const mocks = vi.hoisted(() => ({ getPublicSharedList: vi.fn() }));
vi.mock('next/headers', () => ({
    headers: async () => new Headers({ 'x-forwarded-for': '198.51.100.1, 203.0.113.7' }),
    cookies: async () => ({ get: () => undefined }),
}));
vi.mock('@/lib/research/public-shared-list', () => ({
    getPublicSharedList: mocks.getPublicSharedList,
}));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => (key: string, params?: Record<string, unknown>) =>
        params ? `${key}:${JSON.stringify(params)}` : key,
    getFormat: async () => ({
        formatUserDate: (d: string) => `fecha(${d})`,
        formatNumber: (n: number) => `num(${n})`,
        na: 'N/D',
    }),
    getLocale: async () => 'es',
}));
vi.mock('@/components/research/SharedListCopyButton', () => ({
    SharedListCopyButton: () => <button type="button">copiar</button>,
}));

import PublicSharedListPage, { generateMetadata } from '@/app/(public)/l/[token]/page';

const list = {
    title: 'Cartera defensiva 2026',
    description: 'Mi lista de prueba.',
    author: 'Nico',
    kind: 'model' as const,
    created_at: '2026-12-01T10:00:00Z',
    items: [
        { symbol: 'MSFT', company: 'Microsoft', weight_pct: 40 },
        { symbol: 'SAN.MC', company: null, weight_pct: null },
    ],
};

const params = (token: string) => Promise.resolve({ token });

beforeEach(() => {
    mocks.getPublicSharedList.mockReset();
});

describe('/l/[token]', () => {
    it('token sin lista vigente: aviso honesto, sin título de lista ni símbolos', async () => {
        mocks.getPublicSharedList.mockResolvedValue(null);
        render(await PublicSharedListPage({ params: params('gls_no-existe') }));
        expect(screen.getByText('research.sharedLists.publicTitle')).toBeInTheDocument();
        expect(screen.getByText('research.sharedLists.notFound')).toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /MSFT/ })).not.toBeInTheDocument();
    });

    it('lista vigente: título, autor, tipo y símbolos con su ficha; peso solo si existe', async () => {
        mocks.getPublicSharedList.mockResolvedValue(list);
        render(await PublicSharedListPage({ params: params('gls_vigente') }));
        expect(screen.getByRole('heading', { name: 'Cartera defensiva 2026' })).toBeInTheDocument();
        expect(screen.getByText('research.sharedLists.kindModelBadge')).toBeInTheDocument();
        expect(screen.getByText(/snapshotAt/)).toHaveTextContent(
            'research.sharedLists.snapshotAt:{"date":"fecha(2026-12-01T10:00:00Z)"}',
        );
        expect(screen.getByText(/publicNote/)).toHaveTextContent(
            'research.sharedLists.publicNote:{"author":"Nico"}',
        );
        expect(screen.getByRole('link', { name: 'MSFT' })).toHaveAttribute('href', '/research/MSFT');
        expect(screen.getByRole('link', { name: 'SAN.MC' })).toHaveAttribute(
            'href',
            '/research/SAN.MC',
        );
        // El peso se pinta formateado y solo cuando no es null.
        expect(screen.getByText(/weight/)).toHaveTextContent(
            'research.sharedLists.weight:{"weight":"num(40)"}',
        );
        expect(screen.getAllByText(/weight/)).toHaveLength(1);
    });

    it('metadata: noindex/nofollow y sin referrer, con y sin lista', async () => {
        mocks.getPublicSharedList.mockResolvedValue(list);
        const conLista = await generateMetadata({ params: params('gls_vigente') });
        expect(conLista.title).toBe('Cartera defensiva 2026');
        expect(conLista.robots).toMatchObject({ index: false, follow: false });
        expect(conLista.referrer).toBe('no-referrer');

        mocks.getPublicSharedList.mockResolvedValue(null);
        const sinLista = await generateMetadata({ params: params('gls_no-existe') });
        expect(sinLista.title).toBe('research.sharedLists.publicTitle');
        expect(sinLista.robots).toMatchObject({ index: false, follow: false });
        expect(sinLista.referrer).toBe('no-referrer');
    });
});
