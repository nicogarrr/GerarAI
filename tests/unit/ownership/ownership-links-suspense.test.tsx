vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
import { render, screen } from '@testing-library/react';
import { Suspense } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    managers: vi.fn(), holdings: vi.fn(), changes: vi.fn(), mostBought: vi.fn(), overlap: vi.fn(),
}));
vi.mock('@/lib/actions/ownership.actions', () => ({
    getOwnershipManagers: () => mocks.managers(),
    getManagerHoldings: () => mocks.holdings(),
    getManagerChanges: () => mocks.changes(),
}));
vi.mock('@/lib/actions/investors.actions', () => ({
    getMostBought: () => mocks.mostBought(),
    getPortfolioOverlap: () => mocks.overlap(),
}));
vi.mock('@/app/(root)/ownership/SyncButton', () => ({ default: () => null }));
vi.mock('@/app/(root)/inversores/_components/SyncPortfoliosButton', () => ({ SyncPortfoliosButton: () => null }));

import BackendOffline from '@/components/system/BackendOffline';
import OwnershipPage from '@/app/(root)/ownership/page';
import { MostBought } from '@/app/(root)/ownership/_components/MostBought';
import { Overlap } from '@/app/(root)/ownership/_components/Overlap';

const bought = (name: string) => ({
    name_of_issuer: name, cusip: '111222333', buyers_count: 2, new_count: 1, sellers_count: 0,
    value_usd: 1000, known_value_usd: 1000, missing_value_count: 0, notice: null,
    buyers: [{ slug: 'fund-a', name: 'Fund A', change: 'new' as const, report_date: '2026-09-30' }],
});

beforeEach(() => {
    Object.values(mocks).forEach((m) => m.mockReset());
    mocks.managers.mockResolvedValue({ managers: [{ cik: '0001067983', name: 'Berkshire' }], limitations: ['lim'] });
    mocks.holdings.mockResolvedValue(null);
    mocks.changes.mockResolvedValue(null);
});

describe('MostBought y Overlap: el emisor enlaza al buscador', () => {
    it('MostBought: enlace /search?q= con el nombre codificado', async () => {
        mocks.mostBought.mockResolvedValue({ status: 'ok', managers_compared: 2, managers_without_history: 0, report_dates: ['2026-09-30'], items: [bought('AT&T Inc / Class A')], limitations: [] });
        render(await MostBought({}));
        const link = screen.getByRole('link', { name: 'AT&T Inc / Class A' });
        expect(link).toHaveAttribute('href', '/search?q=AT%26T%20Inc%20%2F%20Class%20A');
    });

    it('Overlap: enlace del emisor comprado al buscador, sin romper el de cada gestor', async () => {
        mocks.overlap.mockResolvedValue({
            status: 'ok', unresolved_positions: 0, not_owned: [bought('Fixture Corp')], positions: [], managers_with_data: 1, managers_without_data: 0, managers_partial: 0, message: null, report_dates: [],
        });
        render(await Overlap({ compras: '1' }));
        const link = screen.getByRole('link', { name: 'Fixture Corp' });
        expect(link).toHaveAttribute('href', '/search?q=Fixture%20Corp');
        expect(screen.getByRole('link', { name: 'Fund A' })).toHaveAttribute('href', '/inversores/fund-a');
    });
});

describe('/ownership: los gestores solo se piden en la vista gestor', () => {
    const page = async (params: Record<string, string>) => render(await OwnershipPage({ searchParams: Promise.resolve(params) }));

    it('vista por defecto (gestor): pide los gestores', async () => {
        await page({});
        expect(mocks.managers).toHaveBeenCalledTimes(1);
    });

    it.each(['mas-compradas', 'solape'])('vista %s: no pide gestores y monta la vista dentro de Suspense', async (vista) => {
        mocks.mostBought.mockResolvedValue({ status: 'sin_datos', managers_compared: 0, managers_without_history: 0, report_dates: [], items: [], limitations: [] });
        mocks.overlap.mockResolvedValue({ status: 'sin_datos', unresolved_positions: 0, not_owned: [], owned: [], managers_compared: 0, limitations: [], report_dates: [] });
        await page({ vista });
        expect(mocks.managers).not.toHaveBeenCalled();
        expect(mocks.holdings).not.toHaveBeenCalled();
    });

    it('en vista gestor, backend caído al pedir gestores enseña BackendOffline; otros errores se propagan', async () => {
        const { AppError } = await import('@/lib/types/errors');
        mocks.managers.mockRejectedValueOnce(new AppError('down', 'EXTERNAL_API_ERROR', 502));
        const element = await OwnershipPage({ searchParams: Promise.resolve({}) }) as { type: unknown; props: { retryHref: string } };
        expect(element.type).toBe(BackendOffline);
        expect(element.props.retryHref).toBe('/ownership');
        const boom = new Error('bug');
        mocks.managers.mockRejectedValueOnce(boom);
        await expect(OwnershipPage({ searchParams: Promise.resolve({}) })).rejects.toBe(boom);
    });

    it('con la vista no-gestor y backend de gestores caído, la página no falla', async () => {
        mocks.managers.mockRejectedValue(new Error('no se debe llamar'));
        mocks.mostBought.mockResolvedValue({ status: 'sin_datos', managers_compared: 0, managers_without_history: 0, report_dates: [], items: [], limitations: [] });
        await expect(page({ vista: 'mas-compradas' })).resolves.toBeDefined();
    });
});

describe('/ownership: Suspense alrededor de las vistas pesadas', () => {
    type El = { type: unknown; props?: { children?: unknown; fallback?: unknown } };
    const find = (node: unknown, pred: (el: El) => boolean): El | null => {
        if (!node || typeof node !== 'object') return null;
        if (Array.isArray(node)) { for (const n of node) { const r = find(n, pred); if (r) return r; } return null; }
        const el = node as El;
        if (pred(el)) return el;
        return find(el.props?.children, pred);
    };
    const suspenseAround = async (vista: string, component: unknown) => {
        mocks.managers.mockResolvedValue({ managers: [], limitations: [] });
        const tree = await OwnershipPage({ searchParams: Promise.resolve({ vista }) });
        const suspense = find(tree, (el) => el.type === Suspense);
        expect(suspense).not.toBeNull();
        expect(find(suspense!.props!.children, (el) => el.type === component)).not.toBeNull();
        expect(suspense!.props!.fallback).toBeTruthy();
        return tree;
    };

    it('mas-compradas: MostBought va dentro de Suspense con un esqueleto oculto a lectores', async () => {
        await suspenseAround('mas-compradas', MostBought);
    });

    it('solape: Overlap va dentro de Suspense', async () => {
        await suspenseAround('solape', Overlap);
    });

    it('en la vista gestor no hay Suspense de vistas', async () => {
        mocks.managers.mockResolvedValue({ managers: [], limitations: [] });
        const tree = await OwnershipPage({ searchParams: Promise.resolve({}) });
        expect(find(tree, (el) => el.type === MostBought || el.type === Overlap)).toBeNull();
    });
});
