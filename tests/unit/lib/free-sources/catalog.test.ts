import { describe, expect, it } from 'vitest';

import { FREE_SOURCES, freeIndicatorsForHorizon, freeSourcesEnabled, freeSourcesFor, parseFiscalAvgRate, parseFiscalDebt, parseFrankfurterEurUsd } from '@/lib/free-sources/catalog';

describe('fuentes gratuitas por horizonte', () => {
    it('cada plazo tiene fuentes sin clave y ninguna promete tiempo real', () => {
        for (const horizon of ['intradia', 'corto', 'medio', 'largo'] as const) {
            expect(freeSourcesFor(horizon).length).toBeGreaterThan(0);
        }
        for (const source of FREE_SOURCES) {
            expect(source.keyless).toBe(true);
            expect(source.cadence).not.toContain('tiempo real');
        }
        expect(freeSourcesFor('largo').map((s) => s.id)).toContain('treasury-fiscal');
        expect(freeSourcesFor('intradia').map((s) => s.id)).toContain('kraken-coinbase');
    });

    it('filtra indicadores por plazo: intradía no recibe fuentes diarias/mensuales', () => {
        const indicators = [
            parseFiscalDebt({ data: [{ tot_pub_debt_out_amt: '38000000000000', record_date: '2026-12-11' }] })!,
            parseFrankfurterEurUsd({ date: '2026-12-12', rate: 1.16 })!,
        ];
        expect(freeIndicatorsForHorizon(indicators, 'intradia')).toEqual([]);
        expect(freeIndicatorsForHorizon(indicators, 'corto').map((i) => i.id)).toEqual(['ecb-eurusd']);
        expect(freeIndicatorsForHorizon(indicators, 'medio')).toHaveLength(2);
        expect(freeIndicatorsForHorizon(indicators, 'largo')).toHaveLength(2);
    });

    it('el flag nace apagado', () => {
        expect(freeSourcesEnabled({})).toBe(false);
        expect(freeSourcesEnabled({ FREE_SOURCES_ENABLED: '1' })).toBe(true);
        expect(freeSourcesEnabled({ FREE_SOURCES_ENABLED: 'true' })).toBe(false);
    });

    it('parsea FiscalData y Frankfurter, y rechaza basura sin inventar', () => {
        expect(parseFiscalAvgRate({ data: [{ security_desc: 'Total Marketable', avg_interest_rate_amt: '3.25', record_date: '2026-11-30' }] })?.value).toBe(3.25);
        expect(parseFiscalAvgRate({ data: [] })).toBeNull();
        expect(parseFiscalDebt({ data: [{ tot_pub_debt_out_amt: '38000000000000', record_date: '2026-12-11' }] })?.unit).toBe('usd');
        expect(parseFrankfurterEurUsd({ date: '2026-12-12', rate: 1.16 })?.value).toBe(1.16);
        expect(parseFrankfurterEurUsd({ date: '2026-12-12', rates: { USD: 1.17 } })?.value).toBe(1.17);
        expect(parseFrankfurterEurUsd(null)).toBeNull();
        expect(parseFrankfurterEurUsd({ date: '2026-12-12', rate: 0 })).toBeNull();
    });
});
