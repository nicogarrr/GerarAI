import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { RelatedTickersStrip } from '@/components/research/RelatedTickersStrip';
import { relatedTickerView, type RelatedTicker } from '@/lib/news-related-tickers';

// Chip ETF de la tira con cierre datado y variacion (captura Fidelity de
// referencia: cada ticker relacionado, ETF incluido, con precio y variacion).
const etf = (over: Partial<RelatedTicker> = {}): RelatedTicker => ({
    ticker: 'UFO', name: 'Procure Space ETF', kind: 'etf', weight_pct: 3.5,
    holdings_as_of: '2026-12-01', source_url: 'https://procureetfs.com/x.csv',
    currency: 'USD', price: 30.25, date: '2026-12-09', change_pct: 1.53, ...over,
});

describe('chip ETF de la tira con cierre datado', () => {
    it('muestra peso, cierre y variacion en castellano', () => {
        render(<RelatedTickersStrip items={[etf()]} />);
        const list = screen.getByRole('list', { name: 'Tickers relacionados' });
        const chip = within(list).getByText('UFO').closest('li')!;
        expect(within(chip).getByText(/3,5 % del ETF · 30,25/)).toBeVisible();
        expect(within(chip).getByText('+1,53 %')).toBeVisible();
        expect(chip).toHaveAttribute('title', 'ETF Procure Space ETF · peso del ticker segun holdings oficiales al 2026-12-01 · cierre 2026-12-09');
    });

    it('en ingles: weight, close and change', () => {
        const view = relatedTickerView(etf({ price: 30.25, change_pct: -0.96 }), 'en');
        expect(view.priceText).toBe('3.5% of the ETF · $30.25');
        expect(view.changeText).toBe('-0.96%');
        expect(view.tone).toBe('down');
        expect(view.title).toContain('· close 2026-12-09');
    });

    it('sin variacion medible: fecha corta del cierre, nunca 0 %', () => {
        const view = relatedTickerView(etf({ change_pct: null }), 'es');
        expect(view.priceText).toContain('30,25');
        expect(view.changeText).toBe('');
        expect(view.dateText).toBe('09/12');
        expect(view.tone).toBe('none');
    });

    it('sin cierre del ETF: solo el peso, como antes', () => {
        const view = relatedTickerView(etf({ price: null, date: null, change_pct: null }), 'es');
        expect(view.priceText).toBe('3,5 % del ETF');
        expect(view.changeText).toBe('');
        expect(view.dateText).toBe('');
        expect(view.title).not.toContain('cierre');
    });

    it('JEDI en EUR se formatea en euros', () => {
        const view = relatedTickerView(etf({ ticker: 'JEDI', currency: 'EUR', price: 12.34 }), 'es');
        expect(view.priceText).toContain('12,34');
        expect(view.priceText).toContain('€');
    });
});

describe('chip ETF con enlace a la fuente oficial', () => {
    it('el chip enlaza a la pagina oficial de holdings del emisor', () => {
        render(<RelatedTickersStrip items={[etf({ holdings_page: 'https://procureetfs.com/ufo/' })]} />);
        const link = screen.getByRole('link', { name: /UFO/ });
        expect(link).toHaveAttribute('href', 'https://procureetfs.com/ufo/');
        expect(link).toHaveAttribute('rel', 'noopener noreferrer');
        expect(link).toHaveAttribute('target', '_blank');
    });

    it('sin pagina oficial o sin https: texto plano, nunca un enlace inventado', () => {
        const { rerender } = render(<RelatedTickersStrip items={[etf({ holdings_page: null })]} />);
        expect(screen.queryByRole('link', { name: /UFO/ })).toBeNull();
        rerender(<RelatedTickersStrip items={[etf({ holdings_page: 'http://inseguro.example/x' })]} />);
        expect(screen.queryByRole('link', { name: /UFO/ })).toBeNull();
    });
});

describe('reservas del auditor: fecha del cierre y enlace externo', () => {
    it('la fecha corta del cierre se ve tambien cuando hay variacion', () => {
        const view = relatedTickerView(etf({ change_pct: 1.53 }), 'es');
        expect(view.changeText).toMatch(/\+1,53\s?%/);
        expect(view.dateText).toBe('09/12');
    });

    it('sin precio (cierre antiguo oculto por el backend): solo el peso', () => {
        const view = relatedTickerView(etf({ price: null, change_pct: null, date: '2026-11-20' }), 'es');
        expect(view.priceText).toBe('3,5 % del ETF');
        expect(view.dateText).toBe('');
    });

    it('el enlace externo avisa: target _blank, rel noopener noreferrer y aria-label', () => {
        render(<RelatedTickersStrip items={[etf({ holdings_page: 'https://procureetfs.com/ufo/' } as Partial<RelatedTicker>)]} />);
        const link = screen.getByRole('link', { name: /UFO/ });
        expect(link).toHaveAttribute('href', 'https://procureetfs.com/ufo/');
        expect(link).toHaveAttribute('target', '_blank');
        expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'));
        expect(link).toHaveAttribute('rel', expect.stringContaining('noreferrer'));
        expect(link).toHaveAttribute('aria-label', expect.stringContaining('pestana nueva'));
    });

    it('sin holdings_page https el chip no es enlace', () => {
        const view = relatedTickerView(etf({ holdings_page: undefined } as Partial<RelatedTicker>), 'es');
        expect(view.href).toBe('');
    });
});
