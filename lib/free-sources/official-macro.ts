import type { TranslationKey } from '../i18n/t';

export const OFFICIAL_MACRO_PROVIDERS = {
    ecb: {
        flag: 'FREE_SOURCES_ECB_MRO_ENABLED',
        path: '/api/macro-calendar/ecb?subset=mro',
        attribution: 'Source: ECB statistics',
        url: 'https://data.ecb.europa.eu/data/datasets/FM/FM.B.U2.EUR.4F.KR.MRR_FR.LEV',
        ids: ['tipo_bce_mro'],
    },
    eurostat: {
        flag: 'FREE_SOURCES_EUROSTAT_UNEMPLOYMENT_ENABLED',
        path: '/api/macro-calendar/eurostat?subset=unemployment',
        attribution: 'Eurostat',
        url: 'https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table',
        ids: ['paro_area_euro', 'paro_espana'],
    },
} as const;

export type OfficialMacroProvider = keyof typeof OFFICIAL_MACRO_PROVIDERS;
const LABELS = {
    tipo_bce_mro: 'markets.horizon.policyRateMro',
    paro_area_euro: 'markets.horizon.unemploymentEuroArea',
    paro_espana: 'markets.horizon.unemploymentSpain',
} as const satisfies Record<string, TranslationKey>;

type MacroId = keyof typeof LABELS;
export type OfficialMacroRow = {
    id: MacroId;
    labelKey: TranslationKey;
    status: 'ready' | 'stale' | 'unavailable';
    value: number | null;
    observed: string | null;
    datasetUpdated: string | null;
    fetchedAt: string | null;
};

export function officialMacroProviders(
    horizon: unknown, env: Record<string, string | undefined>,
): OfficialMacroProvider[] {
    if (env.FREE_SOURCES_ENABLED !== '1' || (horizon !== 'medio' && horizon !== 'largo')) return [];
    return (Object.keys(OFFICIAL_MACRO_PROVIDERS) as OfficialMacroProvider[])
        .filter((provider) => env[OFFICIAL_MACRO_PROVIDERS[provider].flag] === '1');
}

function isoDate(value: unknown): string | null {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const instant = new Date(`${value}T00:00:00Z`);
    return Number.isFinite(instant.getTime()) && instant.toISOString().slice(0, 10) === value ? value : null;
}

function isoMonth(value: unknown): string | null {
    return typeof value === 'string' && /^\d{4}-(?:0[1-9]|1[0-2])$/.test(value) ? value : null;
}

const record = (x: unknown): Record<string, unknown> | null =>
    x !== null && typeof x === 'object' && !Array.isArray(x) ? x as Record<string, unknown> : null;

/** No fall back to arbitrary series, malformed values, future data or zero inferred from absence. */
export function officialMacroRows(provider: OfficialMacroProvider, payload: unknown, today: string): OfficialMacroRow[] {
    const list = record(payload)?.indicators;
    return OFFICIAL_MACRO_PROVIDERS[provider].ids.map((id) => {
        const matches = Array.isArray(list) ? list.map(record).filter((row) => row?.id === id) : [];
        const row = matches.length === 1 ? matches[0] : null;
        const meta = provider === 'ecb'
            ? row?.fuente === 'BCE' && row.tipo === 'cambio' && row.unidad === '%'
            : row?.fuente === 'Eurostat' && row.dataset === 'une_rt_m' && row.geo === (id === 'paro_espana' ? 'ES' : 'EA21');
        const observed = (provider === 'ecb' ? isoDate(row?.periodo) : isoMonth(row?.periodo));
        const notFuture = observed !== null && observed <= (provider === 'ecb' ? today : today.slice(0, 7));
        const numeric = typeof row?.valor === 'number' && Number.isFinite(row.valor)
            && (provider === 'ecb' || (row.valor >= 0 && row.valor <= 100));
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
            datasetUpdated: meta && updated && updated <= today ? updated : null,
            fetchedAt: meta ? fetchedAt : null,
        };
    });
}
