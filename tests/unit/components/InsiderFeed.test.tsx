import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// InsiderFeed usa useRouter() para el botón Reintentar de la rama de error:
// sin App Router montado el hook lanza el invariant. Patrón del repo.
const refresh = vi.fn();
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh, push: vi.fn(), replace: vi.fn() }),
}));

import InsiderFeed, { dedupeFeedTransactions, latestInsiderDate } from '@/components/insider/InsiderFeed';
import type { InsiderFeedResult, InsiderFeedTransaction } from '@/lib/actions/insider.actions';

function tx(over: Partial<InsiderFeedTransaction> = {}): InsiderFeedTransaction {
    return {
        ticker: 'ASTS', insider: 'Doe John', role: 'Officer', officer_title: 'CFO', side: 'compra',
        shares: 1000, price: 12.5, currency: 'USD', form: '4', value: 12500, date: '2026-10-01',
        accession_number: 'a-1', ...over,
    };
}

function feed(over: Partial<InsiderFeedResult> = {}): InsiderFeedResult {
    return {
        status: 'ok', days: 90, side: 'all', count: 1,
        totals: { buy_count: 3, buy_value: 2_500_000, sell_count: 1, sell_value: 0, filings_total: 4, filings_with_transactions: 4, filings_pending: 0 },
        clusters: [], c_suite_buys: [], transactions: [tx()], ...over,
    } as InsiderFeedResult;
}

describe('InsiderFeed', () => {
    it.each([null, { ...feed(), status: 'error' }])('sin histórico muestra aviso (%#)', (f) => {
        render(<InsiderFeed feed={f as InsiderFeedResult | null} side="all" days={90} />);
        expect(screen.getByText(/No se pudo leer el histórico insider/)).toBeInTheDocument();
    });

    it('el aviso de error ofrece Reintentar y refresca la página', () => {
        refresh.mockClear();
        render(<InsiderFeed feed={null} side="all" days={90} />);
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(refresh).toHaveBeenCalledTimes(1);
    });

    it('filtros: enlaces con lado y periodo, y página actual marcada', () => {
        render(<InsiderFeed feed={feed()} side="buy" days={365} />);
        const lado = screen.getByRole('navigation', { name: 'Lado' });
        expect(within(lado).getByRole('link', { name: 'Todas' })).toHaveAttribute('href', '/insider?dias=365');
        expect(within(lado).getByRole('link', { name: 'Compras' })).toHaveAttribute('aria-current', 'page');
        expect(within(lado).getByRole('link', { name: 'Ventas' })).toHaveAttribute('href', '/insider?lado=sell&dias=365');
        const periodo = screen.getByRole('navigation', { name: 'Periodo' });
        expect(within(periodo).getByRole('link', { name: '1 año' })).toHaveAttribute('aria-current', 'page');
        expect(within(periodo).getByRole('link', { name: '90 días' })).toHaveAttribute('href', '/insider?lado=buy');
        expect(within(periodo).getByRole('link', { name: '30 días' })).toHaveAttribute('href', '/insider?lado=buy&dias=30');
    });

    it('con valores por defecto el filtro enlaza a /insider limpio', () => {
        render(<InsiderFeed feed={feed()} side="all" days={90} />);
        expect(within(screen.getByRole('navigation', { name: 'Lado' })).getByRole('link', { name: 'Todas' })).toHaveAttribute('href', '/insider');
    });

    it('totales: importes compactos y guion si falta el valor', () => {
        const f = feed();
        (f.totals as { sell_value: unknown }).sell_value = null;
        render(<InsiderFeed feed={f} side="all" days={90} />);
        expect(screen.getByText('Compras', { selector: 'dt' }).nextSibling?.textContent).toMatch(/^3 · /);
        expect(screen.getByText('Ventas', { selector: 'dt' }).nextSibling?.textContent).toBe('1 · —');
        expect(screen.getByText('Clusters', { selector: 'dt' }).nextSibling?.textContent).toBe('0');
        expect(screen.getByText('Compras CEO/CFO', { selector: 'dt' }).nextSibling?.textContent).toBe('0');
    });

    it('señales: clusters, grandes compras y CEO/CFO con etiqueta institucional', () => {
        render(
            <InsiderFeed
                side="all"
                days={90}
                feed={feed({
                    clusters: [{ ticker: 'AAA', insider_count: 4, total_value: 900000, window_start: '2026-09-01' }],
                    big_buys: [{ ticker: 'BRK', insider: 'Berkshire Hathaway Inc', value: 5_000_000, date: '2026-10-02', accession_number: 'b', tx_line: 1 }],
                    c_suite_buys: [{ ticker: 'CCC', insider: 'Jane Roe', role: 'Officer', officer_title: 'CEO', value: 200000, accession_number: 'c', tx_line: 2 }],
                })}
            />,
        );
        expect(screen.getByRole('heading', { name: 'Clusters de compra' })).toBeInTheDocument();
        expect(screen.getByText('4 insiders')).toBeInTheDocument();
        expect(screen.getByText(/desde /)).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Grandes compras' })).toBeInTheDocument();
        expect(screen.getByText('Institucional')).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Compras de CEO y CFO' })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'CCC' })).toHaveAttribute('href', '/insider?ticker=CCC');
    });

    it('ticker con nombre de empresa en señal y operación; sin nombre no se inventa', () => {
        render(
            <InsiderFeed
                side="all"
                days={90}
                feed={feed({
                    clusters: [{ ticker: 'NVDA', issuer_name: 'NVIDIA CORP', insider_count: 3, total_value: 900000, window_start: '2026-09-01' }],
                    transactions: [tx({ issuer_name: 'AST SPACEMOBILE INC' }), tx({ ticker: 'ZZZ', issuer_name: 'ZZZ', accession_number: 'a-9' })],
                })}
            />,
        );
        expect(screen.getByText('Nvidia Corp')).toBeInTheDocument();
        expect(screen.getByText('Ast Spacemobile Inc')).toBeInTheDocument();
        expect(screen.getAllByText('ZZZ')).toHaveLength(1);
    });

    it('cluster con importes ausentes: mínimo conocido con aviso, nunca como total; sin dato, N/D', () => {
        render(
            <InsiderFeed
                side="all"
                days={90}
                feed={feed({
                    clusters: [
                        { ticker: 'AAA', insider_count: 4, total_value: null, known_total_value: 100000, window_value_missing: 2, window_start: '2026-09-01' },
                        { ticker: 'BBB', insider_count: 2, total_value: null, known_total_value: null, window_value_missing: 3, window_start: '2026-09-01' },
                        { ticker: 'CCC', insider_count: 3, total_value: 175000, known_total_value: 175000, window_value_missing: 0, window_start: '2026-09-01' },
                    ],
                })}
            />,
        );
        // Mínimo explícito con aviso de importes ausentes.
        expect(screen.getByText(/≥ 100\.000.*US\$.*como mínimo · 2 sin importe/)).toBeInTheDocument();
        // Sin ningún importe conocido: N/D, nunca un 0 ni una suma parcial.
        expect(screen.getByText('importe N/D')).toBeInTheDocument();
        // Ventana completa: el total se muestra tal cual, sin «mínimo».
        expect(screen.getByText('175.000 US$')).toBeInTheDocument();
        expect(screen.queryByText(/175\.000.*como mínimo/)).not.toBeInTheDocument();
    });

    it('sin señales no pinta sus secciones', () => {
        render(<InsiderFeed feed={feed()} side="all" days={90} />);
        expect(screen.queryByRole('heading', { name: 'Clusters de compra' })).not.toBeInTheDocument();
        expect(screen.queryByRole('heading', { name: 'Grandes compras' })).not.toBeInTheDocument();
    });

    it('sin operaciones lo dice', () => {
        render(<InsiderFeed feed={feed({ transactions: [] })} side="all" days={90} />);
        expect(screen.getByText('Sin operaciones en este periodo.')).toBeInTheDocument();
    });

    it('operaciones: divisa, enlace a fuente, tramos, 10b5-1 y orígenes no SEC', () => {
        const txs = [
            tx({ source_url: 'https://sec.gov/x', tranches: 3, rule_10b5_1: true }),
            tx({ ticker: 'LLOY', form: 'PDMR', currency: 'GBP', accession_number: 'a-2', side: 'venta' }),
            tx({ ticker: 'SHOP', form: 'CA-INSIDER', currency: null, accession_number: 'a-3' }),
            tx({ ticker: 'NONE', currency: 'XXXX', price: null, value: null, shares: null, date: null, accession_number: 'a-4', insider: null }),
        ];
        render(<InsiderFeed feed={feed({ transactions: txs })} side="all" days={90} />);
        const table = screen.getByRole('table');
        const rows = within(table).getAllByRole('row');
        expect(rows).toHaveLength(5);
        expect(within(rows[1]).getByRole('link', { name: /12\.500/ })).toHaveAttribute('href', 'https://sec.gov/x');
        expect(within(rows[1]).getByText('3 tramos · precio medio')).toBeInTheDocument();
        expect(within(rows[1]).getByText('Plan 10b5-1')).toBeInTheDocument();
        expect(within(rows[2]).getByText('PDMR (Reino Unido)')).toBeInTheDocument();
        expect(within(rows[3]).getByText('Canadá · fuente no oficial')).toBeInTheDocument();
        expect(within(rows[3]).getByText('Divisa no informada')).toBeInTheDocument();
        expect(within(rows[4]).getAllByText('—').length).toBeGreaterThan(0);
        // Tabla responsiva única (2026-11-14): cada dato aparece una sola vez.
        expect(screen.getAllByText('Divisa no informada')).toHaveLength(1);
        expect(screen.getByText(/Fuente: tracefour/)).toBeInTheDocument();
        const sedi = screen.getByRole('link', { name: 'SEDI' });
        expect(sedi).toHaveAttribute('href', 'https://www.sedi.ca');
        // Caja real 44×44 (auditoría móvil 29-nov-2026: 24 px en prod).
        expect(sedi.className).toContain('min-h-11 min-w-11');
        expect(screen.getAllByRole('link', { name: /12\.500/ })).toHaveLength(1);
    });


    it('el feed no repite el aviso único de fechas futuras de /insider', () => {
        render(<InsiderFeed feed={feed({ excluded_future_rows: 2 })} side="all" days={90} />);
        expect(screen.queryByRole('status')).toBeNull();
        expect(screen.queryByText(/fecha futura/i)).toBeNull();
    });

    it('sin exclusiones no pinta aviso', () => {
        render(<InsiderFeed feed={feed({ excluded_future_rows: 0 })} side="all" days={90} />);
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });
});

it.each(['unverified', 'inconsistent'] as const)('PDMR %s: single responsive row explains missing money without claiming zero', (quality) => {
    render(<InsiderFeed feed={feed({transactions:[tx({form:'PDMR', price:null, value:null, currency:'USD', monetary_verification:quality, shares:18137})]})} side="all" days={90} />);
    const expected = quality === 'inconsistent' ? /Precio e importe inconsistentes con el documento original/ : /Precio e importe sin verificar/;
    expect(screen.getAllByText(expected)).toHaveLength(1);
    expect(screen.getAllByText(expected)[0]).toHaveTextContent('No se usan para calcular flujos.');
    expect(screen.getAllByText('18.137')).toHaveLength(1);
});

it('PDMR cached raw money is not displayed even before the response cache refreshes', () => {
    render(<InsiderFeed feed={feed({transactions:[tx({form:'PDMR', price:987.65, value:987654, currency:'USD'})]})} side="all" days={90} />);
    expect(screen.queryByText(/987/)).toBeNull();
});

it('frescura: la fecha más reciente sale de todas las secciones y nunca del futuro', () => {
    expect(latestInsiderDate(['2026-10-01', null, '2026-10-05T00:00:00Z'], '2026-10-06')).toBe('2026-10-05');
    // Caché anterior a la cuarentena con fecha futura: no es frescura.
    expect(latestInsiderDate(['2026-10-01', '2027-01-01'], '2026-10-06')).toBe('2026-10-01');
    expect(latestInsiderDate([null, undefined], '2026-10-06')).toBeNull();
});

it('operación exacta duplicada (REPX) se pinta una vez y la tabla pagina 25', () => {
    const repx = tx({ ticker: 'REPX', accession_number: 'repx-1' });
    // Misma fila visible bajo otro accession (copia/enmienda): una sola.
    expect(dedupeFeedTransactions([repx, { ...repx }, tx({ ticker: 'REPX', accession_number: 'repx-2' })])).toHaveLength(1);
    // Tramo distinto (otras acciones) se conserva.
    expect(dedupeFeedTransactions([repx, tx({ ticker: 'REPX', accession_number: 'repx-2', shares: 999 })])).toHaveLength(2);
    const many = Array.from({ length: 30 }, (_, i) => tx({ ticker: `T${i}`, accession_number: `a-${i}`, insider: `Insider ${i}` }));
    render(<InsiderFeed feed={feed({ transactions: [repx, { ...repx }, ...many] })} side="all" days={90} />);
    expect(screen.getAllByText('REPX')).toHaveLength(1);
    expect(screen.getAllByRole('navigation', { name: /Operaciones/ })).toHaveLength(2);
    expect(screen.queryByText('T29')).not.toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: 'Siguiente' })[0]);
    expect(screen.getByText('T29')).toBeInTheDocument();
});
