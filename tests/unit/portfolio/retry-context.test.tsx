import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AppError } from '@/lib/types/errors';
import CorporateActionsPage from '@/app/(root)/corporate-actions/page';
import PortfolioIntelligencePage from '@/app/(root)/portfolio/intelligence/page';
import TaxesPage from '@/app/(root)/taxes/page';

vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'fixture' }) }));
vi.mock('@/components/system/BackendOffline', () => ({
    default: ({ retryHref }: { retryHref: string }) => <a href={retryHref}>Reintentar</a>,
}));
vi.mock('@/lib/actions/corporate-actions.actions', () => ({ getCorporateActions: () => unavailable() }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
    getPortfolioIntelligence: () => unavailable(), getPortfolioRiskMatrix: async () => null,
}));
vi.mock('@/lib/actions/taxes.actions', () => ({
    getTaxHoldings: async () => [], getTaxReport: () => unavailable(),
    getModelo720Thresholds: async () => null, getModelo720File: async () => null, getTaxAssistant: async () => null,
}));

async function unavailable() {
    throw new AppError('offline', 'RESEARCH_API_ERROR', 503);
}

function expectRetry(href: string) {
    expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', href);
}

describe('Reintentar conserva la vista validada, sin reenviar otros parámetros', () => {
    it('mantiene la empresa al volver a los eventos corporativos', async () => {
        render(await CorporateActionsPage({ searchParams: Promise.resolve({ ticker: ' foo.mc ' }) }));
        expectRetry('/corporate-actions?ticker=FOO.MC');
    });
    it('un ticker con caracteres reservados sigue siendo un solo parámetro', async () => {
        render(await CorporateActionsPage({ searchParams: Promise.resolve({ ticker: 'FOO&B' }) }));
        expectRetry('/corporate-actions?ticker=FOO%26B');
    });
    it('sin empresa sigue mostrando la lista general', async () => {
        render(await CorporateActionsPage({ searchParams: Promise.resolve({}) }));
        expectRetry('/corporate-actions');
    });
    it('respeta ambas tablas desplegadas y los años de análisis', async () => {
        render(await PortfolioIntelligencePage({ searchParams: Promise.resolve({ years: '3', contribucion: 'todas', atribucion: 'todas' }) }));
        expectRetry('/portfolio/intelligence?years=3&benchmark=sp500&contribucion=todas&atribucion=todas');
    });
    it('conserva el benchmark válido elegido, no lo sustituye por el predeterminado', async () => {
        render(await PortfolioIntelligencePage({ searchParams: Promise.resolve({ years: '3', benchmark: 'nasdaq100', atribucion: 'todas' }) }));
        expectRetry('/portfolio/intelligence?years=3&benchmark=nasdaq100&atribucion=todas');
    });
    it('no reenvía estados de tabla desconocidos ni años fuera de rango', async () => {
        render(await PortfolioIntelligencePage({ searchParams: Promise.resolve({ years: '99', benchmark: 'no-es-un-benchmark&bc1=QQQ', contribucion: 'otra', atribucion: 'todas' }) }));
        expectRetry('/portfolio/intelligence?years=20&benchmark=sp500&atribucion=todas');
    });
    it.each(['modelo720', 'irpf', 'cosecha'])('mantiene ejercicio y pestaña fiscal %s', async tab => {
        render(await TaxesPage({ searchParams: Promise.resolve({ year: '2025', tab }) }));
        expectRetry(`/taxes?year=2025&tab=${tab}`);
    });
    it('el resumen fiscal sigue siendo el destino por defecto', async () => {
        render(await TaxesPage({ searchParams: Promise.resolve({ year: '2025', tab: 'otra' }) }));
        expectRetry('/taxes?year=2025');
    });
});
