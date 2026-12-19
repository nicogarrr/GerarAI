import { describe, expect, it } from 'vitest';

import {
    DATA_PROVIDER_META,
    filterDataProviders,
    keyFitsProvider,
    looksLikeProviderKeyImport,
    parseProviderKeyImport,
} from '@/lib/settings/data-providers';

describe('catálogo de fuentes personales', () => {
    it('cubre las fuentes profesionales con alta oficial https', () => {
        expect(DATA_PROVIDER_META.map((meta) => meta.id)).toEqual([
            'fred',
            'eia',
            'companies_house',
            'openfigi',
            'fmp',
            'finnhub',
            'tiingo',
            'twelvedata',
            'alpaca',
            'alpha_vantage',
            'massive',
            'eodhd',
            'marketaux',
            'intrinio',
        ]);
        for (const meta of DATA_PROVIDER_META) {
            expect(meta.signupUrl.startsWith('https://')).toBe(true);
        }
    });

    it('clasifica sin vender como activas las que no se consumen', () => {
        const usage = Object.fromEntries(DATA_PROVIDER_META.map((m) => [m.id, m.usage]));
        expect(usage.fred).toBe('active');
        expect(usage.alpha_vantage).toBe('stored-only');
        expect(usage.openfigi).toBe('manual');
        expect(usage.tiingo).toBe('manual');
        expect(usage.twelvedata).toBe('active');
        expect(usage.alpaca).toBe('active');
        expect(DATA_PROVIDER_META.find((m) => m.id === 'alpaca')?.requiresSecret).toBe(true);
        expect(usage.eia).toBe('active');
        expect(usage.fmp).toBe('active');
    });
});

describe('parseProviderKeyImport', () => {
    it('acepta solo líneas de las fuentes del catálogo', () => {
        const result = parseProviderKeyImport(
            ['FMP_API_KEY=clave-fmp-1234', 'export FINNHUB_API_KEY="clave-finnhub-99"', ''].join('\n'),
        );
        expect(result.accepted).toEqual({ fmp: 'clave-fmp-1234', finnhub: 'clave-finnhub-99' });
        expect(result.rejectedNames).toEqual([]);
        expect(result.rejectedLines).toBe(0);
    });

    it('rechaza secretos ajenos y texto suelto sin conservar valores', () => {
        const result = parseProviderKeyImport(
            [
                'FRED_API_KEY=clave-fred-1234',
                'DATABASE_URL=postgres://secreto',
                'OPENAI_API_KEY=sk-secreto',
                'esto no es una linea valida',
            ].join('\n'),
        );
        expect(result.accepted).toEqual({ fred: 'clave-fred-1234' });
        expect(result.rejectedNames).toEqual(['DATABASE_URL', 'OPENAI_API_KEY']);
        expect(result.rejectedLines).toBe(1);
        expect(JSON.stringify(result)).not.toContain('secreto');
    });

    it('la clave Alpaca entra por importación y su secreto no', () => {
        const result = parseProviderKeyImport(
            'APCA_API_KEY_ID=clave-alpaca-1234\nAPCA_API_SECRET_KEY=secreto-alpaca-99',
        );
        expect(result.accepted).toEqual({ alpaca: 'clave-alpaca-1234' });
        expect(result.rejectedNames).toEqual(['APCA_API_SECRET_KEY']);
        expect(JSON.stringify(result)).not.toContain('secreto-alpaca');
    });

    it('rechaza valores con espacios o vacíos', () => {
        const result = parseProviderKeyImport('EIA_API_KEY=con espacios\nTIINGO_TOKEN=');
        expect(result.accepted).toEqual({});
        expect(result.rejectedNames).toEqual(['EIA_API_KEY', 'TIINGO_TOKEN']);
    });
});

describe('pegado', () => {
    it('detecta importación multilínea y no una clave suelta', () => {
        expect(looksLikeProviderKeyImport('FMP_API_KEY=x\nFINNHUB_API_KEY=y')).toBe(true);
        expect(looksLikeProviderKeyImport('clave-suelta-123456')).toBe(false);
    });

    it('keyFitsProvider exige formato plausible sin espacios', () => {
        expect(keyFitsProvider('abcd1234efgh5678')).toBe(true);
        expect(keyFitsProvider('corta')).toBe(false);
        expect(keyFitsProvider('con espacios en medio')).toBe(false);
    });
});

describe('filterDataProviders', () => {
    const providers = DATA_PROVIDER_META.map((m) => ({ provider_id: m.id, name: m.id }));
    it('busca por keyword y categoria', () => {
        expect(filterDataProviders(providers, 'polygon', null).map((p) => p.provider_id)).toEqual(['massive']);
        expect(filterDataProviders(providers, '', 'noticias').map((p) => p.provider_id)).toContain('marketaux');
        expect(filterDataProviders(providers, 'inexistente', null)).toEqual([]);
    });
});
