/**
 * Cadena CBOE rica normalizada (flag apagado): fixtures grabados en línea,
 * sin red. El payload imita la forma real de la delayed quotes API de CBOE
 * (data.current_price, data.options[] con bid/ask/iv/griegas/OI/volumen).
 */
import { describe, expect, it } from 'vitest';

import {
    normalizeCboeChainRich,
    optionsChainRichEnabled,
} from '@/lib/market/option-chain-normalized';

const ON = { OPTIONS_CHAIN_RICH_ENABLED: '1' };
const FETCHED_AT = 1_800_000_000_000;

const PAYLOAD = {
    timestamp: '2026-11-17 15:47:43',
    data: {
        current_price: 42.5,
        options: [
            {
                option: 'ASTS261120C00045000',
                bid: 1.1, ask: 1.25, bid_size: 10, ask_size: 12,
                last_trade_price: 1.2, last_trade_time: '2026-11-17T15:47:43',
                iv: 0.85, delta: 0.42, gamma: 0.03, theta: -0.05, vega: 0.04,
                open_interest: 1234, volume: 56,
            },
            {
                // Sin operación y sin IV: nulls honestos, nunca ceros inventados.
                option: 'ASTS261120P00045000',
                bid: 3.0, ask: 3.4, bid_size: 5, ask_size: 5,
                last_trade_price: null, last_trade_time: null,
                iv: null, delta: -0.58, gamma: 0.03, theta: -0.04, vega: 0.04,
                open_interest: 0, volume: 0,
            },
            {
                // Mercado cruzado e IV imposible: bid/ask e IV a null, crossed=true.
                option: 'ASTS261218C00100000',
                bid: 0.2, ask: 0.1, last_trade_price: '', last_trade_time: 'ayer',
                iv: 9.9, delta: 1.7, open_interest: -3,
            },
            // Ajustado (raíz con dígito): descartado, como en sanitizeCboeChain.
            { option: 'ASTS1261120C00045000', bid: 1, ask: 2 },
            { option: 'basura', bid: 1, ask: 2 },
        ],
    },
};

describe('optionsChainRichEnabled', () => {
    it('apagado por defecto; solo 1 exacto enciende', () => {
        expect(optionsChainRichEnabled()).toBe(false);
        expect(optionsChainRichEnabled({})).toBe(false);
        expect(optionsChainRichEnabled({ OPTIONS_CHAIN_RICH_ENABLED: 'true' })).toBe(false);
        expect(optionsChainRichEnabled(ON)).toBe(true);
    });
});

describe('normalizeCboeChainRich', () => {
    it('flag apagado: null aunque el payload sea válido', () => {
        expect(normalizeCboeChainRich(PAYLOAD, FETCHED_AT)).toBeNull();
        expect(normalizeCboeChainRich(PAYLOAD, FETCHED_AT, {})).toBeNull();
    });

    it('normaliza bid/ask/IV/griegas/OI con procedencia y retraso declarados', () => {
        const chain = normalizeCboeChainRich(PAYLOAD, FETCHED_AT, ON);
        expect(chain).not.toBeNull();
        expect(chain!.provenance).toMatchObject({
            source: 'cboe-delayed-quotes',
            delayMinutesMin: 15,
            fetchedAt: FETCHED_AT,
            sourceTimestamp: '2026-11-17 15:47:43',
            underlyingPrice: 42.5,
        });
        expect(chain!.provenance.disclaimerKey).toBe('research.optionsChainRich.disclaimer');
        expect(chain!.contracts).toHaveLength(3);
        const call = chain!.contracts.find((c) => c.callPut === 'call' && c.strike === 45)!;
        expect(call).toMatchObject({
            underlying: 'ASTS', expiry: '2026-11-20', bid: 1.1, ask: 1.25,
            impliedVolatility: 0.85, delta: 0.42, thetaPerDay: -0.05,
            openInterest: 1234, volume: 56, crossed: false,
        });
    });

    it('ausencias e imposibles son null, nunca 0 inventado; cruzado se marca', () => {
        const chain = normalizeCboeChainRich(PAYLOAD, FETCHED_AT, ON)!;
        const put = chain.contracts.find((c) => c.callPut === 'put')!;
        expect(put.lastTradePrice).toBeNull();
        expect(put.impliedVolatility).toBeNull();
        expect(put.openInterest).toBe(0); // 0 publicado sí es dato
        const crossed = chain.contracts.find((c) => c.strike === 100)!;
        expect(crossed.crossed).toBe(true);
        expect(crossed.bid).toBeNull();
        expect(crossed.ask).toBeNull();
        expect(crossed.impliedVolatility).toBeNull();
        expect(crossed.delta).toBeNull();
        expect(crossed.lastTradePrice).toBeNull();
        expect(crossed.lastTradeTime).toBeNull();
        expect(crossed.openInterest).toBeNull();
    });

    it('payload irreconocible o fetchedAt inválido: null, no cadena vacía fingida', () => {
        expect(normalizeCboeChainRich(null, FETCHED_AT, ON)).toBeNull();
        expect(normalizeCboeChainRich({ data: {} }, FETCHED_AT, ON)).toBeNull();
        expect(normalizeCboeChainRich(PAYLOAD, Number.NaN, ON)).toBeNull();
    });
});
