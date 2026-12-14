import { describe, expect, it } from 'vitest';
import { OFFICIAL_MACRO_PROVIDERS, officialMacroProviders, officialMacroRows } from '@/lib/free-sources/official-macro';

const env = {
    FREE_SOURCES_ENABLED: '1',
    FREE_SOURCES_ECB_MRO_ENABLED: '1',
    FREE_SOURCES_EUROSTAT_UNEMPLOYMENT_ENABLED: '1',
};
const today = '2026-12-14';
const ecb = { id: 'tipo_bce_mro', fuente: 'BCE', unidad: '%', tipo: 'cambio', periodo: '2026-09-16', estado: 'ok', valor: 2.65, consultado_en: '2026-12-13T23:00:00+00:00' };
const ea = { id: 'paro_area_euro', fuente: 'Eurostat', dataset: 'une_rt_m', geo: 'EA21', periodo: '2026-10', estado: 'ok', valor: 6.6, actualizado: '2026-12-02', consultado_en: '2026-12-13T23:01:00+00:00' };
const bisUs = { id: 'tipo_oficial_eeuu_bis', fuente: 'BIS', dataset: 'WS_CBPOL', geo: 'US', unidad: '%', periodo: '2026-12-08', estado: 'ok', valor: 3.875, consultado_en: '2026-12-13T23:02:00+00:00' };
const debtEs = { id: 'deuda_publica_espana_fmi', fuente: 'FMI (WEO) vía DBnomics', dataset: 'WEO:2026-10', geo: 'ESP', unidad: '% del PIB', periodo: '2025', estado: 'ok', valor: 100.5, consultado_en: '2026-12-13T23:03:00+00:00' };

describe('official macro rollout', () => {
    it('ECB/Eurostat on by default, master/own emergency off, medium/long only; BIS/DBnomics opt-in', () => {
        expect(officialMacroProviders('largo', {})).toEqual(['ecb', 'eurostat']);
        expect(officialMacroProviders('largo', { FREE_SOURCES_ENABLED: '1' })).toEqual(['ecb', 'eurostat']);
        expect(officialMacroProviders('medio', { ...env, FREE_SOURCES_ENABLED: '0' })).toEqual([]);
        for (const horizon of ['intradia', 'corto', null, undefined, 'bad']) expect(officialMacroProviders(horizon, env)).toEqual([]);
        expect(officialMacroProviders('medio', { ...env, FREE_SOURCES_ECB_MRO_ENABLED: '0' })).toEqual(['eurostat']);
        expect(officialMacroProviders('largo', env)).toEqual(['ecb', 'eurostat']);
        const all = { ...env, FREE_SOURCES_BIS_POLICY_RATES_ENABLED: '1', FREE_SOURCES_DBNOMICS_IMF_ENABLED: '1' };
        expect(officialMacroProviders('largo', all)).toEqual(['ecb', 'eurostat', 'bis', 'dbnomics']);
        expect(officialMacroProviders('corto', all)).toEqual([]);
        expect(officialMacroProviders('medio', { ...all, FREE_SOURCES_BIS_POLICY_RATES_ENABLED: 'true' }))
            .toEqual(['ecb', 'eurostat', 'dbnomics']);
    });
    it('BIS and DBnomics/IMF rows keep attribution, contract and closed-year rules', () => {
        expect(OFFICIAL_MACRO_PROVIDERS.bis.attribution).toContain('Bank for International Settlements');
        expect(OFFICIAL_MACRO_PROVIDERS.dbnomics.attribution).toContain('International Monetary Fund');
        expect(officialMacroRows('bis', { indicators: [bisUs] }, today)[0])
            .toMatchObject({ status: 'ready', value: 3.875, observed: '2026-12-08', observedKind: 'date' });
        expect(officialMacroRows('dbnomics', { indicators: [debtEs] }, today)[0])
            .toMatchObject({ status: 'ready', value: 100.5, observed: '2025', observedKind: 'year' });
        for (const patch of [{ geo: 'GB' }, { dataset: 'WS_EER' }, { periodo: '2026-12-15' }, { valor: 99 }]) {
            expect(officialMacroRows('bis', { indicators: [{ ...bisUs, ...patch }] }, today)[0].value).toBeNull();
        }
        // WEO current-year estimate / projection and non-WEO dataset never show.
        for (const patch of [{ periodo: '2026' }, { periodo: '2027' }, { dataset: 'IFS:2026-10' }, { geo: 'DEU' }, { valor: -1 }]) {
            expect(officialMacroRows('dbnomics', { indicators: [{ ...debtEs, ...patch }] }, today)[0].value).toBeNull();
        }
    });
    it('keeps ECB attribution and effective change versus observed/updated/fetched dates separate', () => {
        expect(OFFICIAL_MACRO_PROVIDERS.ecb.attribution).toBe('Source: ECB statistics');
        expect(officialMacroRows('ecb', { indicators: [ecb] }, today)[0]).toMatchObject({ status: 'ready', value: 2.65, observed: '2026-09-16', datasetUpdated: null, fetchedAt: ecb.consultado_en });
        expect(officialMacroRows('eurostat', { indicators: [ea] }, today)[0]).toMatchObject({ status: 'ready', observed: '2026-10', datasetUpdated: '2026-12-02', fetchedAt: ea.consultado_en });
    });
    it('shows neither fallback values nor noncontract or future observations', () => {
        for (const patch of [{ estado: 'desfasado' }, { aviso: 'pending' }, { valor: '6.6' }, { valor: NaN }, { geo: 'ES' }, { dataset: 'namq_10_gdp' }, { periodo: '2027-01' }]) {
            expect(officialMacroRows('eurostat', { indicators: [{ ...ea, ...patch }] }, today)[0].value).toBeNull();
        }
        expect(officialMacroRows('eurostat', { indicators: [ea, ea] }, today)[0].status).toBe('unavailable');
        expect(officialMacroRows('eurostat', null, today).every(r => r.value === null)).toBe(true);
        expect(officialMacroRows('ecb', { indicators: [{ ...ecb, periodo: '2026-02-30' }] }, today)[0].value).toBeNull();
        expect(officialMacroRows('ecb', { indicators: [{ ...ecb, valor: 0 }] }, today)[0].value).toBe(0);
    });
});
