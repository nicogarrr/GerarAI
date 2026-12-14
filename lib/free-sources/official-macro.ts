import type { TranslationKey } from '../i18n/t';

/**
 * Official macro indicators in Markets (P4), medium/long only. Master
 * switch FREE_SOURCES_ENABLED and the ECB/Eurostat flags are on by
 * default (CC BY 4.0 citing the source, no key; emergency off with
 * =0/false/off). BIS and DBnomics/IMF stay opt-in with their own flag
 * exactly '1' for licensing (BIS commercial clause; IMF commercial
 * reuse needs prior permission), not for lack of adapter.
 */
export const OFFICIAL_MACRO_PROVIDERS = {
    ecb: {
        flag: 'FREE_SOURCES_ECB_MRO_ENABLED',
        path: '/api/macro-calendar/ecb?subset=mro',
        attribution: 'Source: ECB statistics',
        url: 'https://data.ecb.europa.eu/data/datasets/FM/FM.B.U2.EUR.4F.KR.MRR_FR.LEV',
        ids: ['tipo_bce_mro'],
        observedKind: 'effective',
    },
    eurostat: {
        flag: 'FREE_SOURCES_EUROSTAT_UNEMPLOYMENT_ENABLED',
        path: '/api/macro-calendar/eurostat?subset=unemployment',
        attribution: 'Eurostat',
        url: 'https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table',
        ids: ['paro_area_euro', 'paro_espana'],
        observedKind: 'month',
    },
    bis: {
        flag: 'FREE_SOURCES_BIS_POLICY_RATES_ENABLED',
        path: '/api/macro-calendar/bis',
        attribution: 'Source: Bank for International Settlements (BIS)',
        url: 'https://data.bis.org/topics/CBPOL',
        ids: ['tipo_oficial_eeuu_bis', 'tipo_oficial_reino_unido_bis', 'tipo_oficial_zona_euro_bis'],
        observedKind: 'date',
    },
    dbnomics: {
        flag: 'FREE_SOURCES_DBNOMICS_IMF_ENABLED',
        path: '/api/macro-calendar/dbnomics',
        attribution: 'Source: International Monetary Fund, World Economic Outlook Database (via DBnomics)',
        url: 'https://data.imf.org/en/datasets/IMF.RES:WEO',
        ids: ['deuda_publica_espana_fmi', 'deuda_publica_alemania_fmi'],
        observedKind: 'year',
    },
} as const;

export type OfficialMacroProvider = keyof typeof OFFICIAL_MACRO_PROVIDERS;
const LABELS = {
    tipo_bce_mro: 'markets.horizon.policyRateMro',
    paro_area_euro: 'markets.horizon.unemploymentEuroArea',
    paro_espana: 'markets.horizon.unemploymentSpain',
    tipo_oficial_eeuu_bis: 'markets.horizon.policyRateUsBis',
    tipo_oficial_reino_unido_bis: 'markets.horizon.policyRateUkBis',
    tipo_oficial_zona_euro_bis: 'markets.horizon.policyRateEuroAreaBis',
    deuda_publica_espana_fmi: 'markets.horizon.publicDebtSpainImf',
    deuda_publica_alemania_fmi: 'markets.horizon.publicDebtGermanyImf',
} as const satisfies Record<string, TranslationKey>;

type MacroId = keyof typeof LABELS;
export type OfficialMacroRow = {
    id: MacroId;
    labelKey: TranslationKey;
    status: 'ready' | 'stale' | 'unavailable';
    value: number | null;
    observed: string | null;
    observedKind: 'effective' | 'month' | 'date' | 'year';
    datasetUpdated: string | null;
    fetchedAt: string | null;
};

const ON_BY_DEFAULT: ReadonlySet<OfficialMacroProvider> = new Set(['ecb', 'eurostat']);

function apagado(valor: string | undefined): boolean {
    const normalizado = (valor ?? '').trim().toLowerCase();
    return normalizado === '0' || normalizado === 'false' || normalizado === 'off';
}

export function officialMacroProviders(
    horizon: unknown, env: Record<string, string | undefined>,
): OfficialMacroProvider[] {
    if (apagado(env.FREE_SOURCES_ENABLED) || (horizon !== 'medio' && horizon !== 'largo')) return [];
    return (Object.keys(OFFICIAL_MACRO_PROVIDERS) as OfficialMacroProvider[])
        .filter((provider) => ON_BY_DEFAULT.has(provider)
            ? !apagado(env[OFFICIAL_MACRO_PROVIDERS[provider].flag])
            : env[OFFICIAL_MACRO_PROVIDERS[provider].flag] === '1');
}

function isoDate(value: unknown): string | null {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const instant = new Date(`${value}T00:00:00Z`);
    return Number.isFinite(instant.getTime()) && instant.toISOString().slice(0, 10) === value ? value : null;
}

function isoMonth(value: unknown): string | null {
    return typeof value === 'string' && /^\d{4}-(?:0[1-9]|1[0-2])$/.test(value) ? value : null;
}

function isoYear(value: unknown): string | null {
    return typeof value === 'string' && /^\d{4}$/.test(value) ? value : null;
}

const record = (x: unknown): Record<string, unknown> | null =>
    x !== null && typeof x === 'object' && !Array.isArray(x) ? x as Record<string, unknown> : null;

const GEO_BY_ID: Partial<Record<MacroId, string>> = {
    paro_area_euro: 'EA21',
    paro_espana: 'ES',
    tipo_oficial_eeuu_bis: 'US',
    tipo_oficial_reino_unido_bis: 'GB',
    tipo_oficial_zona_euro_bis: 'XM',
    deuda_publica_espana_fmi: 'ESP',
    deuda_publica_alemania_fmi: 'DEU',
};

function metaMatches(provider: OfficialMacroProvider, id: MacroId, row: Record<string, unknown> | null): boolean {
    if (!row) return false;
    switch (provider) {
        case 'ecb':
            return row.fuente === 'BCE' && row.tipo === 'cambio' && row.unidad === '%';
        case 'eurostat':
            return row.fuente === 'Eurostat' && row.dataset === 'une_rt_m' && row.geo === GEO_BY_ID[id];
        case 'bis':
            return row.fuente === 'BIS' && row.dataset === 'WS_CBPOL' && row.geo === GEO_BY_ID[id] && row.unidad === '%';
        case 'dbnomics':
            // Only the verified IMF WEO series; dataset carries its vintage (WEO:2026-10).
            return typeof row.fuente === 'string' && row.fuente.startsWith('FMI (WEO)')
                && row.geo === GEO_BY_ID[id]
                && typeof row.unidad === 'string' && /^%.*PIB$/.test(row.unidad)
                && typeof row.dataset === 'string' && /^WEO(?::\d{4}-\d{2})?$/.test(row.dataset);
    }
}

function valueInRange(provider: OfficialMacroProvider, value: number): boolean {
    switch (provider) {
        case 'ecb': return true;
        case 'eurostat': return value >= 0 && value <= 100;
        case 'bis': return value >= -5 && value <= 30;
        case 'dbnomics': return value >= 0 && value <= 400;
    }
}

/** No fall back to arbitrary series, malformed values, future data or zero inferred from absence. */
export function officialMacroRows(provider: OfficialMacroProvider, payload: unknown, today: string): OfficialMacroRow[] {
    const list = record(payload)?.indicators;
    const observedKind = OFFICIAL_MACRO_PROVIDERS[provider].observedKind;
    return OFFICIAL_MACRO_PROVIDERS[provider].ids.map((id) => {
        const matches = Array.isArray(list) ? list.map(record).filter((row) => row?.id === id) : [];
        const row = matches.length === 1 ? matches[0] : null;
        const meta = metaMatches(provider, id, row);
        const observed = observedKind === 'month' ? isoMonth(row?.periodo)
            : observedKind === 'year' ? isoYear(row?.periodo)
                : isoDate(row?.periodo);
        // WEO: closed year only; the current-year estimate and the
        // projections are never shown as observed data.
        const notFuture = observed !== null && (observedKind === 'year'
            ? observed < today.slice(0, 4)
            : observed <= (observedKind === 'month' ? today.slice(0, 7) : today));
        const numeric = typeof row?.valor === 'number' && Number.isFinite(row.valor)
            && valueInRange(provider, row.valor);
        const updated = provider === 'eurostat' ? isoDate(row?.actualizado) : null;
        const rawFetch = row?.consultado_en;
        const fetchedAt = typeof rawFetch === 'string' && /^\d{4}-\d{2}-\d{2}T/.test(rawFetch)
            && isoDate(rawFetch.slice(0, 10)) && rawFetch.slice(0, 10) <= today
            && Number.isFinite(Date.parse(rawFetch)) ? rawFetch : null;
        const ready = meta && numeric && notFuture && row?.estado === 'ok' && !row.aviso;
        const stale = meta && numeric && notFuture && (row?.estado === 'desfasado' || (row?.estado === 'ok' && Boolean(row.aviso)));
        return {
            id, labelKey: LABELS[id], status: ready ? 'ready' : stale ? 'stale' : 'unavailable',
            value: ready && typeof row?.valor === 'number' ? row.valor : null,
            observed: meta && notFuture ? observed : null,
            observedKind,
            datasetUpdated: meta && updated && updated <= today ? updated : null,
            fetchedAt: meta ? fetchedAt : null,
        };
    });
}
