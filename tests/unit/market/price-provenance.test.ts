import { describe, expect, it } from 'vitest';

import {
    formatPriceProvenance,
    priceProvenanceEnabled,
    priceSourceLabel,
} from '@/lib/market/price-provenance';

describe('priceProvenanceEnabled (encendida por defecto)', () => {
    it('solo false/0/off en el build la apagan', () => {
        expect(priceProvenanceEnabled(undefined)).toBe(true);
        expect(priceProvenanceEnabled('true')).toBe(true);
        expect(priceProvenanceEnabled('1')).toBe(true);
        expect(priceProvenanceEnabled('false')).toBe(false);
        expect(priceProvenanceEnabled(' 0 ')).toBe(false);
        expect(priceProvenanceEnabled('off')).toBe(false);
    });
});

describe('priceSourceLabel', () => {
    it('traduce los identificadores registrados a nombre visible', () => {
        expect(priceSourceLabel('yfinance')).toBe('Yahoo Finance');
        expect(priceSourceLabel('yahoo_finance_intraday')).toBe('Yahoo Finance');
        expect(priceSourceLabel('Finnhub')).toBe('Finnhub');
        // Fuente declarada con paréntesis/coma: BYOK y Yahoo no oficial.
        expect(priceSourceLabel('Alpaca IEX, una bolsa (tu clave)')).toBe('Alpaca IEX, una bolsa (tu clave)');
        expect(priceSourceLabel('Yahoo Finance (no oficial), retraso posible')).toBe('Yahoo Finance (no oficial), retraso posible');
    });

    it('no pinta identificadores internos desconocidos', () => {
        expect(priceSourceLabel('seed_interno_v2')).toBeNull();
        expect(priceSourceLabel(null)).toBeNull();
        expect(priceSourceLabel('  ')).toBeNull();
    });
});

describe('formatPriceProvenance', () => {
    it('misma cifra, misma hora y misma fuente en cada pantalla', () => {
        const provenance = {
            source: 'yfinance',
            date: '2026-12-12',
            registeredAt: '2026-12-12T21:31:00+00:00',
        };
        const text = formatPriceProvenance(provenance, 'es');
        expect(text).toContain('12 dic 2026');
        expect(text).toContain('22:31');
        expect(text).toContain('Yahoo Finance');
        // El instante de cotizacion manda sobre la fecha de sesion.
        const live = formatPriceProvenance(
            { source: 'Finnhub', timestamp: Date.parse('2026-12-12T21:31:00Z') / 1000 },
            'es',
        );
        expect(live).toContain('22:31');
        expect(live).toContain('Finnhub');
    });

    it('con solo fecha de sesion no inventa una hora', () => {
        const text = formatPriceProvenance({ source: 'yfinance', date: '2026-12-12' }, 'es');
        expect(text).toBe('12 dic 2026 · Yahoo Finance');
    });

    it('sin fecha ni fuente devuelve null', () => {
        expect(formatPriceProvenance({}, 'es')).toBeNull();
        expect(formatPriceProvenance({ source: 'seed_interno' }, 'es')).toBeNull();
    });
});
