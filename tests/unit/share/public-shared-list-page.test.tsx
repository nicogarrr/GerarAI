import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';

/**
 * Página pública /l/[token]: un enlace no publicado devuelve 404, sin
 * confundir un fallo transitorio con una revocación. Una lista vigente pinta
 * su título, autor, tipo y sus símbolos enlazados a la ficha, con peso solo
 * cuando existe. Los metadatos nunca dejan indexar el contenido compartido.
 */
const mocks = vi.hoisted(() => ({ getPublicSharedList: vi.fn(), reload: vi.fn(), locale: undefined as 'es' | 'en' | undefined }));
vi.mock('next/navigation', () => ({ notFound: () => { throw new Error('NOT_FOUND'); } }));
vi.mock('@/lib/reload-page', () => ({ reloadPage: mocks.reload }));
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('next/headers', () => ({
    headers: async () => new Headers({ 'x-forwarded-for': '198.51.100.1, 203.0.113.7' }),
    cookies: async () => ({ get: () => undefined }),
}));
vi.mock('@/lib/research/public-shared-list', () => ({
    getPublicSharedList: mocks.getPublicSharedList,
}));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => mocks.locale ? createTranslator(mocks.locale) : (key: string, params?: Record<string, unknown>) =>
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

import SharedListNotFound from '@/app/(public)/l/[token]/not-found';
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
    mocks.reload.mockReset();
    mocks.locale = undefined;
});

describe('/l/[token]', () => {
    it('token revocado: 404 contextual, sin título de lista ni símbolos', async () => {
        mocks.getPublicSharedList.mockResolvedValue(null);
        await expect(PublicSharedListPage({ params: params('gls_no-existe') })).rejects.toThrow('NOT_FOUND');
        render(await SharedListNotFound());
        expect(screen.getByRole('link')).toHaveAttribute('href', '/');
        expect(screen.getByText('research.sharedLists.publicTitle')).toBeInTheDocument();
        expect(screen.getByText('research.sharedLists.notFound')).toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /MSFT/ })).not.toBeInTheDocument();
    });

    it.each([
        ['limited', 'errors.friendly.rateLimit'],
        ['offline', 'errors.friendly.offline'],
    ])('%s no se anuncia como revocación y reintenta solo al pulsar', async (state, key) => {
        mocks.getPublicSharedList.mockResolvedValue(state === 'limited' ? { kind: 'limited', retryAfterSeconds: null } : state);
        render(await PublicSharedListPage({ params: params('gls_local') }));
        expect(mocks.getPublicSharedList).toHaveBeenCalledWith('gls_local', '203.0.113.7');
        expect(screen.getByRole('status')).toHaveTextContent(key);
        expect(screen.queryByText('research.sharedLists.notFound')).toBeNull();
        expect(document.body).not.toHaveTextContent('gls_local');
        expect(mocks.reload).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
        expect(mocks.reload).toHaveBeenCalledTimes(1);
    });

    it('con Retry-After no recarga antes del plazo ni automáticamente después', async () => {
        vi.useFakeTimers();
        try {
            mocks.getPublicSharedList.mockResolvedValue({ kind: 'limited', retryAfterSeconds: 30 });
            render(await PublicSharedListPage({ params: params('gls_local') }));
            expect(screen.getByRole('status')).toHaveTextContent('errors.friendly.rateLimitWait');
            const button = screen.getByRole('button', { name: 'common.actions.retry' });
            expect(button).toBeDisabled();
            fireEvent.click(button);
            act(() => vi.advanceTimersByTime(29_999));
            expect(button).toBeDisabled();
            expect(mocks.reload).not.toHaveBeenCalled();
            act(() => vi.advanceTimersByTime(1));
            expect(button).toBeEnabled();
            expect(mocks.reload).not.toHaveBeenCalled();
            fireEvent.click(button);
            expect(mocks.reload).toHaveBeenCalledTimes(1);
        } finally {
            vi.useRealTimers();
        }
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

    it.each([
        ['es', '', 'Foto congelada de la lista. Solo símbolos y pesos: sin importes. Investigación, no asesoramiento financiero.'],
        ['en', '', 'Frozen list snapshot. Symbols and weights only: no amounts. Research, not financial advice.'],
        ['en', '~parked-fixture', 'Frozen list snapshot. Symbols and weights only: no amounts. Research, not financial advice.'],
    ] as const)('lista pública sin atribución cuando no hay alias público (%s, %s)', async (locale, author, note) => {
        mocks.locale = locale;
        mocks.getPublicSharedList.mockResolvedValue({ ...list, author });
        const { container } = render(await PublicSharedListPage({ params: params('gls_vigente') }));
        expect(screen.getByText(note)).toBeInTheDocument();
        expect(container).not.toHaveTextContent(/@|~parked-fixture/);
        expect(screen.getByRole('link', { name: 'MSFT' })).toHaveAttribute('href', '/research/MSFT');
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
