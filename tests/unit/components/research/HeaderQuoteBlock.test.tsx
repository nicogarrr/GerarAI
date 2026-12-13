import { describe, expect, it, vi } from 'vitest';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';

vi.mock('@/components/research/CompanyHeaderQuote', () => ({ CompanyHeaderQuote: function CompanyHeaderQuote() { return null; } }));

import { HeaderQuoteBlock } from '@/components/research/HeaderQuoteBlock';
import { CompanyHeaderQuote } from '@/components/research/CompanyHeaderQuote';

const snap = { ticker: 'KO', exchange: 'NYSE', currency: 'USD' } as unknown as CompanyMarketSnapshot;

type El = { props: { id?: string; className?: string; children: { type: unknown; props: Record<string, unknown> } } };

describe('HeaderQuoteBlock', () => {
    it('con market resuelto pinta #grafico con CompanyHeaderQuote y le pasa snapshot, quote y compact', async () => {
        const quote = Promise.resolve(null);
        const el = (await HeaderQuoteBlock({ market: Promise.resolve(snap), quote, compact: true })) as unknown as El;
        expect(el.props.id).toBe('grafico');
        expect(el.props.children.type).toBe(CompanyHeaderQuote);
        expect(el.props.children.props).toMatchObject({ snapshot: snap, initialQuote: quote, compact: true });
    });

    it('reenvia la MISMA promesa de quote (identidad) y, sin quote, initialQuote queda undefined', async () => {
        const quote = Promise.resolve(null);
        const withQuote = (await HeaderQuoteBlock({ market: Promise.resolve(snap), quote, compact: false })) as unknown as El;
        expect(withQuote.props.children.props.initialQuote).toBe(quote);
        const other = Promise.resolve(null);
        expect(withQuote.props.children.props.initialQuote).not.toBe(other);
        const without = (await HeaderQuoteBlock({ market: Promise.resolve(snap), compact: false })) as unknown as El;
        expect(without.props.children.props.initialQuote).toBeUndefined();
    });

    it('si el market falla se omite el bloque (null): nunca un precio inventado ni un error', async () => {
        const market = Promise.reject(new Error('finnhub caido'));
        await expect(HeaderQuoteBlock({ market, compact: false })).resolves.toBeNull();
    });

    it('la decisión compacta viaja como children tras el precio y sobrevive sin market', async () => {
        const decision = 'decision-compacta';
        const el = (await HeaderQuoteBlock({ market: Promise.resolve(snap), compact: false, decision })) as unknown as El;
        expect(el.props.children.props.children).toBe(decision);
        const market = Promise.reject(new Error('finnhub caido'));
        const degraded = (await HeaderQuoteBlock({ market, compact: false, decision })) as unknown as { props: { children: unknown } };
        expect(degraded.props.children).toBe(decision);
    });

    it('mientras el market no llega no resuelve (el Suspense de la pagina muestra el esqueleto)', async () => {
        let release!: (s: CompanyMarketSnapshot) => void;
        const market = new Promise<CompanyMarketSnapshot>((r) => { release = r; });
        let done = false;
        const p = HeaderQuoteBlock({ market, compact: false }).then((v) => { done = true; return v; });
        await Promise.resolve();
        await Promise.resolve();
        expect(done).toBe(false);
        release(snap);
        const el = (await p) as unknown as El;
        expect(el.props.children.props.compact).toBe(false);
    });
});
