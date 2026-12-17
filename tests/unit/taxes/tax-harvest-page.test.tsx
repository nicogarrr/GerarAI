import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TaxHarvestPage from '@/app/(root)/taxes/cosecha/page';
import { AppError, AuthenticationError } from '@/lib/types/errors';

const mocks = vi.hoisted(() => ({ harvest: vi.fn(), refresh: vi.fn() }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers({ 'accept-language': 'es-ES' }) }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: mocks.refresh }) }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'fixture' }) }));
vi.mock('@/lib/actions/taxes.actions', () => ({ getTaxHarvest: mocks.harvest }));
vi.mock('@/components/system/BackendOffline', () => ({ default: ({ retryHref }: { retryHref: string }) => <a href={retryHref}>Reintentar</a> }));

const page = (force?: string) => TaxHarvestPage({ searchParams: Promise.resolve({ force }) });
beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-16T10:00:00+01:00'));
    vi.clearAllMocks();
});
afterEach(() => vi.useRealTimers());

describe('Cosecha fiscal, ruta directa', () => {
    it.each([undefined, '1'])('un 429 no se anuncia como falta de informe y conserva la lectura elegida (%s)', async force => {
        mocks.harvest.mockRejectedValueOnce(new AppError('fixture', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 88 }));
        render(await page(force));
        expect(mocks.harvest.mock.calls).toEqual([[2026, force === '1']]);
        expect(screen.getByRole('alert')).toHaveTextContent('Demasiadas peticiones');
        expect(screen.getByRole('button', { name: 'Reintentar en 88 s' })).toBeDisabled();
        expect(screen.queryByText(/Sin informe fiscal disponible/)).not.toBeInTheDocument();
        expect(mocks.refresh).not.toHaveBeenCalled();
    });

    it.each([400, 404])('un rechazo HTTP %i no inventa un informe ausente', async status => {
        const error = new AppError('fixture', 'RESEARCH_API_ERROR', status);
        mocks.harvest.mockRejectedValueOnce(error);
        await expect(page()).rejects.toBe(error);
    });

    it('un 503 sigue ofreciendo recuperar el mismo modo de lectura', async () => {
        mocks.harvest.mockRejectedValueOnce(new AppError('fixture', 'RESEARCH_API_ERROR', 503));
        render(await page('1'));
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/taxes/cosecha?force=1');
    });

    it('una respuesta válida fuera de temporada no se confunde con un fallo', async () => {
        mocks.harvest.mockResolvedValueOnce({ available: false, next_season: '2026-12-31' });
        render(await page());
        expect(screen.getByText('Fuera de temporada')).toBeVisible();
        expect(screen.getByRole('link', { name: 'Calcular bajo demanda' })).toHaveAttribute('href', '/taxes/cosecha?force=1');
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('una sesión caducada se propaga', async () => {
        const error = new AuthenticationError();
        mocks.harvest.mockRejectedValueOnce(error);
        await expect(page()).rejects.toBe(error);
    });
});
