// La página es un server component traducido con getT(): lib/i18n/server lee
// la cookie de locale vía next/headers; sin cookie el locale es «es».
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { ManagerChanges, ManagerHoldings } from '@/lib/actions/ownership.actions';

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

/** 101 filas mezcladas con el borde dentro del corte: 2 altas empatadas en
    posiciones de filing no consecutivas, 95 de relleno (5), 2 ceros y 2
    nulos al final del filing. */
const holdingsMixed = (): ManagerHoldings => {
    const rows: ManagerHoldings['holdings'] = Array.from({ length: 95 }, (_, i) => ({
        ...holdingsRow(i + 1),
        name_of_issuer: `F-${String(i + 1).padStart(3, '0')}`,
        value_usd_thousands: 5,
    }));
    rows.splice(10, 0, { ...holdingsRow(96), name_of_issuer: 'HI-B', value_usd_thousands: 9000 });
    rows.splice(51, 0, { ...holdingsRow(97), name_of_issuer: 'HI-A', value_usd_thousands: 9000 });
    // Un NULL declarado ANTES que un ZERO: si un nulo contara como 0, la
    // estabilidad lo pondría delante del cero y el orden esperado fallaría.
    rows.push({ ...holdingsRow(98), name_of_issuer: 'ZERO-A', value_usd_thousands: 0 });
    rows.push({ ...holdingsRow(99), name_of_issuer: 'NULL-A', value_usd_thousands: null });
    rows.push({ ...holdingsRow(100), name_of_issuer: 'ZERO-B', value_usd_thousands: 0 });
    rows.push({ ...holdingsRow(101), name_of_issuer: 'NULL-B', value_usd_thousands: null });
    return {
        cik: '0001350694',
        manager: 'Bridgewater Associates',
        status: 'ok',
        report_date: '2026-09-30',
        holdings: rows,
        provenance: { source: 'SEC EDGAR', source_kind: 'official', source_url: null, fetched_at: null, coverage: '13F' },
    };
};

const rowNames = (): string[] =>
    screen.getAllByRole('row').slice(1).map((r) => r.getAttribute('aria-label') ?? '');

describe('página de participaciones: orden y nulos del cap (mezcla)', () => {
    it('la vista acotada ordena por valor desc con empates estables y nulos al final, borde dentro del corte', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(holdingsMixed());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694' }) }));
        expect(rowNames()).toEqual([
            'HI-B', 'HI-A', // empate a 9000: orden de filing (HI-B se declaró antes)
            ...Array.from({ length: 95 }, (_, i) => `F-${String(i + 1).padStart(3, '0')}`),
            'ZERO-A', 'ZERO-B', 'NULL-A', // nulos al final; NULL-B cae fuera del corte
        ]);
    });

    it('filas=todas devuelve exactamente el orden del filing, sin ordenar', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(holdingsMixed());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694', filas: 'todas' }) }));
        expect(rowNames()).toEqual([
            ...Array.from({ length: 10 }, (_, i) => `F-${String(i + 1).padStart(3, '0')}`),
            'HI-B',
            ...Array.from({ length: 40 }, (_, i) => `F-${String(i + 11).padStart(3, '0')}`),
            'HI-A',
            ...Array.from({ length: 45 }, (_, i) => `F-${String(i + 51).padStart(3, '0')}`),
            'ZERO-A', 'NULL-A', 'ZERO-B', 'NULL-B',
        ]);
    });
});

const changeRow = (n: number): ManagerChanges['changes'][number] => ({
    change: 'increased',
    name_of_issuer: `MOV-${String(n).padStart(3, '0')}`,
    title_of_class: 'COM',
    cusip: `C${String(n).padStart(8, '0')}`,
    put_call: null,
    shares_latest: n * 2,
    shares_previous: n,
    value_usd_thousands_latest: n * 10,
    value_usd_thousands_previous: 0,
});

/** 150 movimientos: el de mayor variación (MOV-150) va el ÚLTIMO, para que un
    cap por orden de llegada lo deje fuera. */
const changes150 = (): ManagerChanges => ({
    cik: '0001350694',
    manager: 'Bridgewater Associates',
    status: 'ok',
    latest_report: '2026-09-30',
    previous_report: '2026-06-30',
    compared_accessions: null,
    changes: Array.from({ length: 150 }, (_, i) => changeRow(i + 1)),
});

describe('página de participaciones: cap inicial de movimientos del gestor', () => {
    it('con más de 100 movimientos muestra los 100 de mayor variación de valor, con nota y enlace a todos', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(null);
        getManagerChanges.mockResolvedValue(changes150());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694' }) }));
        expect(screen.getByText('MOV-150')).toBeInTheDocument();
        expect(screen.queryByText('MOV-001')).not.toBeInTheDocument();
        expect(screen.getAllByRole('row')).toHaveLength(100 + 1);
        expect(screen.getByText(/100 movimientos de mayor variación de valor declarado de 150/)).toBeInTheDocument();
        const link = screen.getByRole('link', { name: /Mostrar los 150 movimientos/ });
        expect(link).toHaveAttribute('href', '/ownership?cik=0001350694&cambios=todos');
    });

    it('con cambios=todos muestra todos y enlace para volver al cap', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(null);
        getManagerChanges.mockResolvedValue(changes150());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694', cambios: 'todos' }) }));
        expect(screen.getByText('MOV-001')).toBeInTheDocument();
        expect(screen.getAllByRole('row')).toHaveLength(150 + 1);
        const link = screen.getByRole('link', { name: /Mostrar solo los 100 mayores/ });
        expect(link).toHaveAttribute('href', '/ownership?cik=0001350694');
    });

    it('los caps son independientes: filas=todas no expande los movimientos y cambios=todos lo conserva en el enlace', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(holdings150());
        getManagerChanges.mockResolvedValue(changes150());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694', filas: 'todas' }) }));
        // Posiciones expandidas (150), movimientos todavía con cap (100).
        expect(screen.getByText('POS-001')).toBeInTheDocument();
        expect(screen.queryByText('MOV-001')).not.toBeInTheDocument();
        expect(screen.getByText('MOV-150')).toBeInTheDocument();
        const link = screen.getByRole('link', { name: /Mostrar los 150 movimientos/ });
        expect(link).toHaveAttribute('href', '/ownership?cik=0001350694&filas=todas&cambios=todos');
    });

    it('con 100 movimientos o menos no hay cap, nota ni enlaces', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(null);
        const c = changes150();
        c.changes = c.changes.slice(0, 100);
        getManagerChanges.mockResolvedValue(c);
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694' }) }));
        expect(screen.getAllByRole('row')).toHaveLength(100 + 1);
        expect(screen.queryByText(/mayor variación de valor declarado/)).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /Mostrar los/ })).not.toBeInTheDocument();
    });
});

/** 101 movimientos mezclados con el borde dentro del corte: 2 grandes
    empatados no consecutivos, 95 de relleno (delta 5), 2 con delta cero real
    y 2 con ambos valores nulos (variación desconocida). */
const changesMixed = (): ManagerChanges => {
    const rows: ManagerChanges['changes'] = Array.from({ length: 95 }, (_, i) => ({
        ...changeRow(i + 1),
        name_of_issuer: `F-${String(i + 1).padStart(3, '0')}`,
        value_usd_thousands_latest: 5,
        value_usd_thousands_previous: 0,
    }));
    rows.splice(10, 0, { ...changeRow(96), name_of_issuer: 'HI-B', value_usd_thousands_latest: 9000, value_usd_thousands_previous: 100 });
    rows.splice(51, 0, { ...changeRow(97), name_of_issuer: 'HI-A', value_usd_thousands_latest: 9000, value_usd_thousands_previous: 100 });
    // Un NULL declarado ANTES que un ZERO: si la variación desconocida
    // contara como 0, la estabilidad la pondría delante y fallaría el orden.
    rows.push({ ...changeRow(98), name_of_issuer: 'ZERO-A', value_usd_thousands_latest: 0, value_usd_thousands_previous: 0 });
    rows.push({ ...changeRow(99), name_of_issuer: 'NULL-A', value_usd_thousands_latest: null, value_usd_thousands_previous: null });
    rows.push({ ...changeRow(100), name_of_issuer: 'ZERO-B', value_usd_thousands_latest: 0, value_usd_thousands_previous: 0 });
    rows.push({ ...changeRow(101), name_of_issuer: 'NULL-B', value_usd_thousands_latest: null, value_usd_thousands_previous: null });
    return {
        cik: '0001350694',
        manager: 'Bridgewater Associates',
        status: 'ok',
        latest_report: '2026-09-30',
        previous_report: '2026-06-30',
        compared_accessions: null,
        changes: rows,
    };
};

describe('página de participaciones: orden y nulos del cap de movimientos (mezcla)', () => {
    it('la vista acotada ordena por variación desc con empates estables y desconocidas al final, borde dentro del corte', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(null);
        getManagerChanges.mockResolvedValue(changesMixed());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694' }) }));
        expect(rowNames()).toEqual([
            'HI-B', 'HI-A', // empate a 8900: orden de llegada (HI-B primero)
            ...Array.from({ length: 95 }, (_, i) => `F-${String(i + 1).padStart(3, '0')}`),
            'ZERO-A', 'ZERO-B', 'NULL-A', // desconocidas al final; NULL-B cae fuera
        ]);
    });

    it('cambios=todos devuelve exactamente el orden de entrada, sin ordenar', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(null);
        getManagerChanges.mockResolvedValue(changesMixed());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694', cambios: 'todos' }) }));
        expect(rowNames()).toEqual([
            ...Array.from({ length: 10 }, (_, i) => `F-${String(i + 1).padStart(3, '0')}`),
            'HI-B',
            ...Array.from({ length: 40 }, (_, i) => `F-${String(i + 11).padStart(3, '0')}`),
            'HI-A',
            ...Array.from({ length: 45 }, (_, i) => `F-${String(i + 51).padStart(3, '0')}`),
            'ZERO-A', 'NULL-A', 'ZERO-B', 'NULL-B',
        ]);
    });
});

/** Signos y filtro: 98 de relleno (delta 5) y, AL FINAL del filing, un alta con
    previous nulo (7000), una salida con latest nulo (6000) y una reducción
    (5900), que DEBEN entrar en el corte; más una fila «unchanged» enorme que
    nunca debe aparecer. */
const changesSigns = (): ManagerChanges => {
    const rows: ManagerChanges['changes'] = Array.from({ length: 98 }, (_, i) => ({
        ...changeRow(i + 1),
        name_of_issuer: `F-${String(i + 1).padStart(3, '0')}`,
        value_usd_thousands_latest: 5,
        value_usd_thousands_previous: 0,
    }));
    rows.push({ ...changeRow(200), name_of_issuer: 'UNCH', change: 'unchanged', value_usd_thousands_latest: 99999, value_usd_thousands_previous: 0 });
    rows.push({ ...changeRow(201), name_of_issuer: 'ALTA', value_usd_thousands_latest: 7000, value_usd_thousands_previous: null });
    rows.push({ ...changeRow(202), name_of_issuer: 'SALIDA', change: 'decreased', value_usd_thousands_latest: null, value_usd_thousands_previous: 6000 });
    rows.push({ ...changeRow(203), name_of_issuer: 'REDUCE', change: 'decreased', value_usd_thousands_latest: 3000, value_usd_thousands_previous: 8900 });
    return { ...changesMixed(), changes: rows };
};

describe('página de participaciones: signo, lado nulo y filtro del cap de movimientos', () => {
    it('altas, salidas y reducciones grandes entran en el corte por |variación|; unchanged nunca aparece', async () => {
        getOwnershipManagers.mockResolvedValue({ managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] });
        getManagerHoldings.mockResolvedValue(null);
        getManagerChanges.mockResolvedValue(changesSigns());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694' }) }));
        expect(rowNames()).toEqual([
            'ALTA', 'SALIDA', 'REDUCE', // 7000, 6000, 5900 (un lado nulo cuenta 0)
            ...Array.from({ length: 97 }, (_, i) => `F-${String(i + 1).padStart(3, '0')}`),
        ]);
        expect(screen.queryByText('UNCH')).not.toBeInTheDocument();
    });
});

describe('página de participaciones: enlaces simétricos entre las dos tablas', () => {
    const managers = { managers: [{ cik: '0001350694', name: 'Bridgewater Associates' }], limitations: [] };

    it('con cambios=todos, los enlaces de posiciones conservan cambios=todos (expandir y volver al cap)', async () => {
        getOwnershipManagers.mockResolvedValue(managers);
        getManagerHoldings.mockResolvedValue(holdings150());
        getManagerChanges.mockResolvedValue(changes150());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694', cambios: 'todos' }) }));
        expect(screen.getByRole('link', { name: /Mostrar las 150 posiciones/ })).toHaveAttribute('href', '/ownership?cik=0001350694&filas=todas&cambios=todos');
    });

    it('con filas=todas y cambios=todos, «mostrar solo las 100 mayores» de posiciones conserva cambios=todos y el de movimientos conserva filas=todas', async () => {
        getOwnershipManagers.mockResolvedValue(managers);
        getManagerHoldings.mockResolvedValue(holdings150());
        getManagerChanges.mockResolvedValue(changes150());
        render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001350694', filas: 'todas', cambios: 'todos' }) }));
        expect(screen.getByRole('link', { name: /Mostrar solo las 100 mayores/ })).toBeInTheDocument();
        const links = screen.getAllByRole('link', { name: /Mostrar solo/ }).map((l) => l.getAttribute('href'));
        expect(links).toContain('/ownership?cik=0001350694&cambios=todos');
        expect(links).toContain('/ownership?cik=0001350694&filas=todas');
    });
});

it('shows a retry notice after a manager read error without hiding the successful panel', async () => {
    getManagerHoldings.mockResolvedValue(holdingsWith('2026-11-10T17:30:00+00:00'));
    getManagerChanges.mockRejectedValue(new Error('internal detail'));
    render(await OwnershipPage({ searchParams: Promise.resolve({ cik: '0001067983' }) }));
    expect(screen.getByRole('alert')).toHaveTextContent('No se pudieron cargar los datos');
    expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/ownership?cik=0001067983');
    expect(screen.getByText(/Datos obtenidos el/)).toBeInTheDocument();
    expect(screen.queryByText(/internal detail/)).toBeNull();
});
