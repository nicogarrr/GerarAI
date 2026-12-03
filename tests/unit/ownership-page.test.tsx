// La página es un server component traducido con getT(): lib/i18n/server lee
// la cookie de locale vía next/headers; sin cookie el locale es «es».
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { ManagerHoldings } from '@/lib/actions/ownership.actions';

/**
 * /ownership: la proveniencia puede llegar con fetched_at nulo (el backend
 * declara nula una fecha de descarga que no conoce en vez de fabricar el
 * momento de la petición). Sin fecha real NO se pinta la etiqueta «Datos
 * obtenidos el …»: un «N/D» ahí sugeriría una descarga sin datar.
 */
const getOwnershipManagers = vi.fn();
const getManagerHoldings = vi.fn();
const getManagerChanges = vi.fn();
vi.mock('@/lib/actions/ownership.actions', () => ({
    getOwnershipManagers: () => getOwnershipManagers(),
    getManagerHoldings: () => getManagerHoldings(),
    getManagerChanges: () => getManagerChanges(),
}));
vi.mock('@/app/(root)/ownership/SyncButton', () => ({ default: () => null }));
vi.mock('@/app/(root)/ownership/_components/MostBought', () => ({ MostBought: () => null }));
vi.mock('@/app/(root)/ownership/_components/Overlap', () => ({ Overlap: () => null }));
vi.mock('@/app/(root)/inversores/_components/SyncPortfoliosButton', () => ({ SyncPortfoliosButton: () => null }));

import OwnershipPage from '@/app/(root)/ownership/page';

const holdingsWith = (fetched_at: string | null): ManagerHoldings => ({
    cik: '0001067983',
    manager: 'Berkshire Hathaway',
    status: 'ok',
    report_date: '2026-09-30',
    holdings: [],
    provenance: {
        source: 'SEC EDGAR',
        source_kind: 'official',
        source_url: null,
        fetched_at,
        coverage: '13F',
    },
});

beforeEach(() => {
    getOwnershipManagers.mockReset();
    getManagerHoldings.mockReset();
    getManagerChanges.mockReset();
    getOwnershipManagers.mockResolvedValue({
        managers: [{ cik: '0001067983', name: 'Berkshire Hathaway' }],
        limitations: [],
    });
    getManagerChanges.mockResolvedValue(null);
});

describe('página de participaciones (ownership)', () => {
    it('proveniencia con fetched_at nulo: no pinta la etiqueta «Datos obtenidos»', async () => {
        getManagerHoldings.mockResolvedValue(holdingsWith(null));
        render(await OwnershipPage({ searchParams: Promise.resolve({}) }));
        expect(screen.queryByText(/Datos obtenidos/)).not.toBeInTheDocument();
    });

    it('proveniencia con fetched_at real: pinta la etiqueta con la fecha', async () => {
        getManagerHoldings.mockResolvedValue(holdingsWith('2026-11-10T17:30:00+00:00'));
        render(await OwnershipPage({ searchParams: Promise.resolve({}) }));
        expect(screen.getByText(/Datos obtenidos el/)).toBeInTheDocument();
    });
});

const holdingsRow = (n: number): ManagerHoldings['holdings'][number] => ({
    accession_number: 'acc-1',
    is_amendment: false,
    name_of_issuer: `POS-${String(n).padStart(3, '0')}`,
    title_of_class: 'COM',
    cusip: `C${String(n).padStart(8, '0')}`,
    value_usd_thousands: n * 10,
    shares: n,
    share_type: 'SH',
    put_call: null,
    investment_discretion: 'SOLE',
    filing_url: null,
});

/** 150 filas «tal como se declaró»: la de mayor valor (POS-150) va la ÚLTIMA,
    para que un cap por orden de filing la deje fuera. */
const holdings150 = (): ManagerHoldings => ({
    cik: '0001350694',
    manager: 'Bridgewater Associates',
    status: 'ok',
    report_date: '2026-09-30',
    holdings: Array.from({ length: 150 }, (_, i) => holdingsRow(i + 1)),
    provenance: { source: 'SEC EDGAR', source_kind: 'official', source_url: null, fetched_at: null, coverage: '13F' },
});

describe('página de participaciones: cap inicial de filas del 13F', () => {
    it('con más de 100 posiciones muestra las 100 mayores por valor declarado, con nota y enlace a todas', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(holdings150());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694' }) }));
        // POS-150 es la de mayor valor y va última «as filed»: con cap por
        // valor aparece; POS-001 (la menor) no.
        expect(screen.getByText('POS-150')).toBeInTheDocument();
        expect(screen.queryByText('POS-001')).not.toBeInTheDocument();
        expect(screen.getAllByRole('row')).toHaveLength(100 + 1); // + cabecera
        expect(screen.getByText(/100 posiciones de mayor valor declarado de 150/)).toBeInTheDocument();
        const link = screen.getByRole('link', { name: /Mostrar las 150 posiciones/ });
        expect(link).toHaveAttribute('href', '/ownership?cik=0001350694&filas=todas');
    });

    it('con filas=todas muestra el informe completo en orden de filing y enlace para volver al cap', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(holdings150());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694', filas: 'todas' }) }));
        expect(screen.getByText('POS-001')).toBeInTheDocument();
        expect(screen.getAllByRole('row')).toHaveLength(150 + 1);
        expect(screen.queryByText(/mayor valor declarado/)).not.toBeInTheDocument();
        const link = screen.getByRole('link', { name: /Mostrar solo las 100 mayores/ });
        expect(link).toHaveAttribute('href', '/ownership?cik=0001350694');
    });

    it('con 100 posiciones o menos no hay cap, nota ni enlaces', async () => {
        const h = holdings150();
        h.holdings = h.holdings.slice(0, 100);
        getManagerHoldings.mockResolvedValue(h);
        render(await OwnershipPage({ searchParams: Promise.resolve({}) }));
        expect(screen.getAllByRole('row')).toHaveLength(100 + 1);
        expect(screen.queryByText(/mayor valor declarado/)).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /Mostrar las/ })).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /Mostrar solo/ })).not.toBeInTheDocument();
    });
});
