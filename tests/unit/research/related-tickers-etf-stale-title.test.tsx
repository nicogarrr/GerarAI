import { describe, expect, it } from 'vitest';
import { relatedTickerView, type RelatedTicker } from '@/lib/news-related-tickers';

// Precio oculto por cierre antiguo (backend: MAX_QUOTE_AGE_DAYS): el chip
// muestra solo el peso y el title explica la fecha del ultimo cierre
// conocido. Veracidad: ni precio sin fecha, ni ausencia sin explicacion.
const etf = (over: Partial<RelatedTicker> = {}): RelatedTicker => ({
    ticker: 'UFO', name: 'Procure Space ETF', kind: 'etf', weight_pct: 3.5,
    holdings_as_of: '2026-12-01', currency: 'USD',
    price: null, date: '2026-11-20', change_pct: null, ...over,
});

describe('precio oculto por cierre antiguo', () => {
    it('el title explica la fecha del ultimo cierre conocido (es)', () => {
        const view = relatedTickerView(etf(), 'es');
        expect(view.priceText).toBe('3,5 % del ETF');
        expect(view.dateText).toBe('');
        expect(view.title).toContain('ultimo cierre conocido 2026-11-20, sin precio mostrable');
    });

    it('en ingles: last known close', () => {
        const view = relatedTickerView(etf(), 'en');
        expect(view.title).toContain('last known close 2026-11-20, no displayable price');
    });

    it('texto neutro: tambien vale si el precio falta por dato malo, no solo por antiguedad', () => {
        const view = relatedTickerView(etf({ date: '2026-12-09', price: null }), 'es');
        expect(view.title).not.toContain('antiguo');
        expect(view.title).toContain('sin precio mostrable');
    });

    it('sin cierre conocido en absoluto: el title no menciona cierre', () => {
        const view = relatedTickerView(etf({ date: null }), 'es');
        expect(view.title).not.toContain('cierre');
    });
});
