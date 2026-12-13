import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import HistoricalStressPage from '@/app/(root)/portfolio/stress/page';
import { AppError } from '@/lib/types/errors';

const getHistoricalStress = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/historical-stress.actions', () => ({ getHistoricalStress }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => ({ value: 'es' }) }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
vi.mock('@/components/system/BackendOffline', () => ({
    default: ({ retryHref }: { retryHref: string }) => <a href={retryHref}>Reintentar</a>,
}));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: (props: { name: string; defaultValue?: string }) => <input {...props} />,
}));

const page = (ticker?: string | string[]) => HistoricalStressPage({ searchParams: Promise.resolve({ ticker }) });

beforeEach(() => {
    getHistoricalStress.mockReset().mockResolvedValue({
        generated_at: '2026-10-28T00:00:00Z', mode: 'portfolio', data_kind: 'adjusted_close',
        portfolio: [], companies: [],
    });
});

describe('estrés histórico: filtro, vacío y recuperación', () => {
    it.each([{ ticker: ['ONE', 'TWO'] }, { ticker: 'A/B' }, { ticker: 'A'.repeat(21) }])(
        'rechaza un ticker no unívoco o incorrecto sin pedir un informe', async ({ ticker }) => {
            render(await page(ticker));
            expect(screen.getByText('Ticker no válido.')).toBeVisible();
            expect(screen.getByRole('link', { name: 'Volver' })).toHaveAttribute('href', '/portfolio/stress');
            expect(getHistoricalStress).not.toHaveBeenCalled();
        },
    );

    it('mantiene la búsqueda disponible cuando no hay posiciones', async () => {
        render(await page());
        expect(screen.getByText(/Sin posiciones de renta variable/)).toBeVisible();
        expect(screen.getByRole('textbox')).toHaveAttribute('name', 'ticker');
        expect(getHistoricalStress).toHaveBeenCalledWith(undefined);
    });

    it('al fallar el servicio, conserva el símbolo normalizado y codificado al reintentar', async () => {
        getHistoricalStress.mockRejectedValue(new AppError('offline', 'EXTERNAL_API_ERROR'));
        render(await page(' ^gspc '));
        expect(getHistoricalStress).toHaveBeenCalledWith('^GSPC');
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/portfolio/stress?ticker=%5EGSPC');
    });
});
