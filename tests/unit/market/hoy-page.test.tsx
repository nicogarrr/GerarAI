/**
 * /hoy (IAW-09): un fallo del proveedor NO se presenta como «sin datos»
 * legítimo — se declara el error con reintento manual — y la carga fría
 * está acotada por conPlazo (mismo plazo que /resumenes). La ausencia
 * legítima (proveedor responde sin cambios medibles) sigue diciendo
 * «sin datos».
 */
import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    locale: 'es',
    getLiveMarketGroup: vi.fn(),
}));

vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
    headers: async () => new Headers(),
}));
vi.mock('next/navigation', () => ({
    notFound: () => { throw new Error('NEXT_NOT_FOUND'); },
    usePathname: () => '/hoy',
}));
vi.mock('next/link', () => ({
    default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) =>
        <a href={href} {...rest}>{children}</a>,
}));
vi.mock('@/lib/actions/live-quotes.actions', () => ({
    getLiveMarketGroup: mocks.getLiveMarketGroup,
}));

import HoyPage from '@/app/(root)/hoy/page';
import type { LiveQuote } from '@/lib/market/live-quotes';

function quote(symbol: string, changePercent: number | null, timestamp: number | null = 1_700_000_000): LiveQuote {
    return {
        symbol,
        nameKey: 'ibex',
        kind: 'indice',
        unit: 'index',
        decimals: 2,
        price: 100,
        change: changePercent,
        changePercent,
        timestamp,
        currency: null,
        session: 'regular',
        exchangeName: null,
        instrumentType: null,
    } as LiveQuote;
}

const snapshot = (quotes: LiveQuote[]) => ({ groups: [{ quotes }], fetchedAt: 1_700_000_000_000 });

async function renderHtml() {
    const page = await HoyPage();
    const { prelude } = await prerender(page);
    return new Response(prelude).text();
}

beforeEach(() => {
    mocks.locale = 'es';
    mocks.getLiveMarketGroup.mockReset();
});

describe('/hoy: fallo honesto, ausencia legítima y lectura normal', () => {
    it('el proveedor falla: se declara el error con reintento, nunca «sin datos»', async () => {
        mocks.getLiveMarketGroup.mockRejectedValue(new Error('proveedor caído'));
        const html = await renderHtml();
        expect(html).toContain('No se han podido cargar las cotizaciones');
        expect(html).toContain('>Reintentar<');
        expect(html).toContain('href="/hoy"');
        expect(html).not.toContain('Todavía no hay índices');
    });

    it('el proveedor responde sin cambios medibles: ausencia legítima «sin datos»', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([quote('^IBEX', null)]));
        const html = await renderHtml();
        expect(html).toContain('Todavía no hay índices');
        expect(html).not.toContain('No se han podido cargar las cotizaciones');
    });

    it('lectura normal: el pulso agregado se pinta con la sesión medida', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([
            quote('A', 0.4), quote('B', 0.3), quote('C', 0.2), quote('D', 0.1), quote('E', -3),
        ]));
        const html = await renderHtml();
        expect(html).toContain('Pulso en positivo');
        expect(html).toContain('Sin fecha de referencia: 5');
        expect(html).not.toContain('No se han podido cargar las cotizaciones');
        expect(html).not.toContain('Todavía no hay índices');
    });
});
