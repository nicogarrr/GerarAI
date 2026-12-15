import { describe, expect, it } from 'vitest';
import { translateMessage } from '@/lib/i18n/translate';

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

    it('localiza el catálogo sin cambiar la cobertura, las fuentes cableadas ni el texto ES por defecto', () => {
        const all = new Set<string>();
        for (const horizon of ['intradia', 'corto', 'medio', 'largo'] as const) {
            const fallback = freeSourcesFor(horizon);
            const es = freeSourcesFor(horizon, (key) => translateMessage('es', key));
            const en = freeSourcesFor(horizon, (key) => translateMessage('en', key));
            expect(es).toEqual(fallback);
            expect(en.map(({ id, horizons, wired, keyless }) => ({ id, horizons, wired, keyless })))
                .toEqual(fallback.map(({ id, horizons, wired, keyless }) => ({ id, horizons, wired, keyless })));
            for (const source of en) {
                all.add(source.id);
                expect(source.cadence).not.toBe(fallback.find((item) => item.id === source.id)?.cadence);
            }
        }
        expect(all.size).toBe(FREE_SOURCES.length);
    });

    it('filtra indicadores por plazo: intradía no recibe fuentes diarias/mensuales', () => {
        const indicators = [
            parseFiscalDebt({ data: [{ tot_pub_debt_out_amt: '38000000000000', record_date: '2026-12-11' }] })!,
            parseFrankfurterEurUsd({ date: '2026-12-12', base: 'EUR', quote: 'USD', rate: 1.16 }, '2026-12-15')!,
        ];
        expect(freeIndicatorsForHorizon(indicators, 'intradia')).toEqual([]);
        expect(freeIndicatorsForHorizon(indicators, 'corto').map((i) => i.id)).toEqual(['ecb-eurusd']);
        expect(freeIndicatorsForHorizon(indicators, 'medio')).toHaveLength(2);
        expect(freeIndicatorsForHorizon(indicators, 'largo')).toHaveLength(2);
    });

    it('P4: ESEF catalogada sin servir; BCE/Eurostat/BIS/DBnomics cableados tras flag propio', () => {
        const byId = new Map(FREE_SOURCES.map((source) => [source.id, source]));
        expect(byId.get('esef')).toMatchObject({ horizons: ['medio', 'largo'], wired: false, keyless: true });
        expect(byId.get('esef')?.license).toContain('no se sirve');
        // BIS/DBnomics cableados solo medio/largo y tras flag de licencia.
        expect(byId.get('dbnomics')).toMatchObject({ horizons: ['medio', 'largo'], wired: true });
        expect(byId.get('bis')).toMatchObject({ horizons: ['medio', 'largo'], wired: true });
        expect(byId.get('ecb-data')?.wired).toBe(true);
        expect(byId.get('eurostat')?.wired).toBe(true);
        // Cableado no crea indicadores nuevos en el fan-out por plazo.
        expect(freeIndicatorsForHorizon([], 'largo')).toEqual([]);
    });

    it('el maestro nace encendido y se apaga con 0/false/off', () => {
        expect(freeSourcesEnabled({})).toBe(true);
        expect(freeSourcesEnabled({ FREE_SOURCES_ENABLED: '1' })).toBe(true);
        expect(freeSourcesEnabled({ FREE_SOURCES_ENABLED: 'true' })).toBe(true);
        expect(freeSourcesEnabled({ FREE_SOURCES_ENABLED: '0' })).toBe(false);
        expect(freeSourcesEnabled({ FREE_SOURCES_ENABLED: ' off ' })).toBe(false);
    });

    it('parsea FiscalData y Frankfurter, y rechaza basura sin inventar', () => {
        expect(parseFiscalAvgRate({ data: [{ security_desc: 'Total Marketable', avg_interest_rate_amt: '3.25', record_date: '2026-11-30' }] })?.value).toBe(3.25);
        expect(parseFiscalAvgRate({ data: [] })).toBeNull();
        expect(parseFiscalDebt({ data: [{ tot_pub_debt_out_amt: '38000000000000', record_date: '2026-12-11' }] })?.unit).toBe('usd');
        expect(parseFrankfurterEurUsd({ date: '2026-12-12', rate: 1.16 }, '2026-12-15')?.value).toBe(1.16);
        expect(parseFrankfurterEurUsd({ date: '2026-12-12', rates: { USD: 1.17 } }, '2026-12-15')?.value).toBe(1.17);
        expect(parseFrankfurterEurUsd(null)).toBeNull();
        expect(parseFrankfurterEurUsd({ date: '2026-12-12', rate: 0 }, '2026-12-15')).toBeNull();
    });

    it('EUR/USD BCE: par invertido, fecha inválida/futura o foto caducada no se pintan como actuales', () => {
        // Auditoría 2026-12-15: Mercados enseñaba 1,0754 y la conversión
        // de cartera implicaba ≈1,176; una foto vieja o el par al revés
        // no puede presentarse como referencia de hoy.
        const hoy = '2026-12-15';
        expect(parseFrankfurterEurUsd({ date: '2026-12-14', base: 'EUR', quote: 'USD', rate: 1.0754 }, hoy)?.value).toBe(1.0754);
        expect(parseFrankfurterEurUsd({ date: '2026-12-14', base: 'USD', quote: 'EUR', rate: 0.9299 }, hoy)).toBeNull();
        expect(parseFrankfurterEurUsd({ date: '2026-12-14', base: 'EUR', quote: 'GBP', rate: 0.85 }, hoy)).toBeNull();
        expect(parseFrankfurterEurUsd({ date: '14/12/2026', rate: 1.0754 }, hoy)).toBeNull();
        expect(parseFrankfurterEurUsd({ date: '2026-12-16', rate: 1.0754 }, hoy)).toBeNull();
        // 7 días (fin de semana + festivos TARGET) entra; 8 ya es caducado.
        expect(parseFrankfurterEurUsd({ date: '2026-12-08', rate: 1.0754 }, hoy)).not.toBeNull();
        expect(parseFrankfurterEurUsd({ date: '2026-12-07', rate: 1.176 }, hoy)).toBeNull();
    });
});

describe('Fiscal Data: distinguishes a reported zero from missing observations', () => {
    const date = '2024-02-29';
    const rate = (value: unknown, period: unknown = date) => ({ security_desc: 'Total Marketable', avg_interest_rate_amt: value, record_date: period });
    const debt = (value: unknown, period: unknown = date) => ({ tot_pub_debt_out_amt: value, record_date: period });

    it.each([null, undefined, '', ' ', false, true, [], [0], {}, 'NaN', '0x12', Number.POSITIVE_INFINITY])('rejects invalid value %j', (value) => {
        expect(parseFiscalAvgRate({ data: [rate(value)] })).toBeNull();
        expect(parseFiscalDebt({ data: [debt(value)] })).toBeNull();
    });

    it.each([0, '0', '0.00'])('accepts a reported zero %j on a valid leap day', (value) => {
        expect(parseFiscalAvgRate({ data: [rate(value)] })?.value).toBe(0);
        expect(parseFiscalDebt({ data: [debt(value)] })?.date).toBe(date);
        expect(parseFiscalDebt({ data: [debt(value)] })?.value).toBe(0);
    });

    it.each(['2026-02-29', '2026-04-31', '2026-13-01', '0000-01-01', '2026-2-04', '2026-11-25T00:00:00Z', null])('rejects invalid date %j', (period) => {
        expect(parseFiscalAvgRate({ data: [rate(1, period)] })).toBeNull();
        expect(parseFiscalDebt({ data: [debt(1, period)] })).toBeNull();
    });

    it('handles bad rows without silently substituting a prior debt figure', () => {
        expect(parseFiscalAvgRate({ data: [null, [], rate('3.25')] })?.value).toBe(3.25);
        expect(parseFiscalAvgRate({ data: [rate('', '2025-01-02'), rate('3.25', '2025-01-01')] })).toBeNull();
        expect(parseFiscalDebt({ data: [null, debt(1)] })).toBeNull();
        expect(parseFiscalDebt({ data: [debt('', '2025-01-02'), debt('10', '2025-01-01')] })).toBeNull();
    });
});
