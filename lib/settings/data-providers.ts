/**
 * Catálogo de presentación de las fuentes personales (BYOK de datos).
 *
 * El catálogo cerrado y la verdad de uso viven en el backend
 * (`data-engine/app/services/provider_catalog.py` + consumidores con
 * `resolve_provider_key`); aquí solo va lo que la UI necesita y el backend
 * no expone: enlace oficial de alta/clave, nombres de variable aceptados
 * al importar pegando líneas, y la clasificación honesta de consumo:
 *
 * - `active`: hay un consumidor con contexto de espacio que usa la clave
 *   guardada (con fallback a la clave global de la plataforma).
 * - `manual`: el consumidor existe pero solo corre si alguien lo encola o
 *   lo lanza a mano; guardar la clave no programa ninguna tarea.
 * - `stored-only`: hoy ningún consumidor usa la clave del espacio; se
 *   guarda cifrada y nada más. No se vende como activa.
 *
 * Clasificación verificada contra el código (2026-12-16):
 * - eia: `energy_flows` resuelve la clave del espacio.
 * - companies_house: evidencia + conector `client_for_tenant`.
 * - fmp: `POST /companies/{ticker}/refresh/fmp` con `client_for_tenant`.
 * - finnhub: backfill de perfiles del espacio (`backfill_finnhub_profiles`).
 * - openfigi: solo el script manual `sync_instruments --enrich-openfigi`;
 *   sin clave funciona anónimo con límite menor.
 * - tiingo: actor de ingesta sin cron; solo si se encola.
 * - twelvedata: precio de ficha BYOK (/quote, 1 crédito) + ingesta FX
 *   manual; el precio solo corre en la sesión del dueño de la clave.
 * - alpaca: precio de ficha BYOK clave+secreto (IEX gratis, SIP si el
 *   plan lo incluye), solo en la sesión del dueño, sin caché compartida.
 * - fred: WACC usa la clave del espacio para la tasa libre de riesgo.
 * - alpha_vantage: `client_for_tenant` existe sin consumidor (solo cuota
 *   en la ruta de salud); la clave del espacio aún no se consume.
 */

export type DataProviderUsage = 'active' | 'manual' | 'stored-only';

export type DataProviderMeta = {
    id: string;
    /** Par clave+secreto (Alpaca): el formulario pide los dos campos. */
    requiresSecret?: boolean;
    /** Alta oficial / página de la clave en la web del proveedor. */
    signupUrl: string;
    usage: DataProviderUsage;
    /** Nombres de variable aceptados al importar líneas `NOMBRE=clave`. */
    envNames: readonly string[];
    categories: readonly string[];
    keywords: string;
};

export const DATA_PROVIDER_META: readonly DataProviderMeta[] = [
    {
        id: 'fred',
        signupUrl: 'https://fred.stlouisfed.org/docs/api/api_key.html',
        usage: 'active',
        envNames: ['FRED_API_KEY', 'FRED_KEY'],
        categories: ['macro','tipos'],
        keywords: 'fred',
    },
    {
        id: 'eia',
        signupUrl: 'https://www.eia.gov/opendata/register.php',
        usage: 'active',
        envNames: ['EIA_API_KEY', 'EIA_KEY'],
        categories: ['energia','macro'],
        keywords: 'eia',
    },
    {
        id: 'companies_house',
        signupUrl: 'https://developer.company-information.service.gov.uk/get-started',
        usage: 'active',
        envNames: ['COMPANIES_HOUSE_API_KEY', 'COMPANIESHOUSE_API_KEY'],
        categories: ['empresas','filings'],
        keywords: 'companies house',
    },
    {
        id: 'openfigi',
        signupUrl: 'https://www.openfigi.com/user/signup',
        usage: 'manual',
        envNames: ['OPENFIGI_API_KEY'],
        categories: ['identificadores'],
        keywords: 'openfigi',
    },
    {
        id: 'fmp',
        signupUrl: 'https://site.financialmodelingprep.com/register',
        usage: 'active',
        envNames: ['FMP_API_KEY'],
        categories: ['precios','fundamentales','noticias'],
        keywords: 'fmp',
    },
    {
        id: 'finnhub',
        signupUrl: 'https://finnhub.io/register',
        usage: 'active',
        envNames: ['FINNHUB_API_KEY', 'FINNHUB_TOKEN'],
        categories: ['precios','fundamentales','noticias'],
        keywords: 'finnhub',
    },
    {
        id: 'tiingo',
        signupUrl: 'https://www.tiingo.com/account/api/token',
        usage: 'manual',
        envNames: ['TIINGO_API_KEY', 'TIINGO_API_TOKEN', 'TIINGO_TOKEN'],
        categories: ['precios','noticias'],
        keywords: 'tiingo',
    },
    {
        id: 'twelvedata',
        signupUrl: 'https://twelvedata.com/register',
        usage: 'active',
        envNames: ['TWELVEDATA_API_KEY', 'TWELVE_DATA_API_KEY', 'TWELVEDATA_TOKEN'],
        categories: ['precios','fundamentales','forex'],
        keywords: 'twelvedata',
    },
    {
        id: 'alpaca',
        signupUrl: 'https://app.alpaca.markets/paper/dashboard/overview',
        usage: 'active',
        requiresSecret: true,
        // Solo la clave entra por importación de líneas; el secreto se
        // pega en su campo (una línea APCA_API_SECRET_KEY se rechaza).
        envNames: ['APCA_API_KEY_ID', 'ALPACA_API_KEY_ID', 'ALPACA_API_KEY'],
        categories: ['precios'],
        keywords: 'alpaca iex sip tiempo real precios eeuu',
    },
    {
        id: 'alpha_vantage',
        signupUrl: 'https://www.alphavantage.co/support/#api-key',
        usage: 'stored-only',
        envNames: ['ALPHA_VANTAGE_API_KEY', 'ALPHAVANTAGE_API_KEY', 'ALPHA_VANTAGE_KEY'],
        categories: ['precios','fundamentales','noticias','macro'],
        keywords: 'alpha vantage',
    },
    { id: 'massive', signupUrl: 'https://massive.com/dashboard/signup', usage: 'stored-only', envNames: ['MASSIVE_API_KEY', 'POLYGON_API_KEY'], categories: ['precios','noticias','opciones'], keywords: 'massive polygon intradia opciones tiempo real' },
    { id: 'eodhd', signupUrl: 'https://eodhd.com/register', usage: 'stored-only', envNames: ['EODHD_API_KEY', 'EODHD_API_TOKEN'], categories: ['precios','fundamentales','noticias'], keywords: 'eodhd global europa espana fundamentales' },
    { id: 'marketaux', signupUrl: 'https://www.marketaux.com/register', usage: 'stored-only', envNames: ['MARKETAUX_API_KEY', 'MARKETAUX_API_TOKEN'], categories: ['noticias'], keywords: 'marketaux noticias sentimiento ticker' },
    { id: 'intrinio', signupUrl: 'https://intrinio.com/signup', usage: 'stored-only', envNames: ['INTRINIO_API_KEY'], categories: ['precios','fundamentales'], keywords: 'intrinio fundamentales xbrl profesional' },
];

export const DATA_PROVIDER_CATEGORIES = ['precios','fundamentales','noticias','macro','energia','empresas','forex','opciones','identificadores','filings','tipos'] as const;

/** Filtro buscable del catalogo: nombre, id, variables, categorias y keywords. */
export function filterDataProviders<T extends { provider_id: string; name: string }>(
    providers: readonly T[], query: string, category: string | null,
): T[] {
    const q = query.trim().toLowerCase();
    return providers.filter((provider) => {
        const meta = dataProviderMeta(provider.provider_id);
        if (category && !(meta?.categories ?? []).includes(category)) return false;
        if (!q) return true;
        const haystack = [provider.name, provider.provider_id, meta?.keywords ?? '', ...(meta?.categories ?? []), ...(meta?.envNames ?? [])].join(' ').toLowerCase();
        return q.split(/\s+/).every((word) => haystack.includes(word));
    });
}

export function dataProviderMeta(id: string): DataProviderMeta | undefined {
    return DATA_PROVIDER_META.find((meta) => meta.id === id);
}

const ENV_NAME_TO_PROVIDER = new Map<string, string>(
    DATA_PROVIDER_META.flatMap((meta) => meta.envNames.map((name) => [name, meta.id] as const)),
);

export type ProviderKeyImport = {
    /** provider_id -> clave pegada (solo líneas del catálogo). */
    accepted: Record<string, string>;
    /** Nombres de variable rechazados (nunca sus valores). */
    rejectedNames: string[];
    /** Líneas rechazadas sin nombre de variable reconocible. */
    rejectedLines: number;
};

/**
 * Importa varias claves pegadas como líneas `NOMBRE=clave`.
 *
 * Solo se aceptan las variables de las fuentes del catálogo: cualquier
 * otra línea (un `.env` completo, secretos ajenos, texto suelto) se
 * rechaza y se cuenta sin conservar su valor. Nada de esto sale del
 * navegador: el resultado rellena campos que el usuario revisa antes
 * de guardar.
 */
export function parseProviderKeyImport(text: string): ProviderKeyImport {
    const accepted: Record<string, string> = {};
    const rejectedNames: string[] = [];
    let rejectedLines = 0;
    for (const rawLine of text.split(/\r?\n/)) {
        const line = rawLine.trim();
        if (!line) continue;
        const match = /^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(line);
        if (!match) {
            rejectedLines += 1;
            continue;
        }
        const name = match[1].toUpperCase();
        const providerId = ENV_NAME_TO_PROVIDER.get(name);
        let value = match[2].trim();
        if (
            (value.startsWith('"') && value.endsWith('"') && value.length >= 2) ||
            (value.startsWith("'") && value.endsWith("'") && value.length >= 2)
        ) {
            value = value.slice(1, -1).trim();
        }
        if (!providerId || !value || /\s/.test(value)) {
            if (!rejectedNames.includes(name)) rejectedNames.push(name);
            continue;
        }
        accepted[providerId] = value;
    }
    return { accepted, rejectedNames, rejectedLines };
}

/** ¿El texto pegado parece una importación de varias líneas `NOMBRE=clave`? */
export function looksLikeProviderKeyImport(text: string): boolean {
    const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    if (lines.length < 2) return false;
    return lines.some((line) => /^(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=/.test(line));
}

/**
 * ¿La clave pegada "encaja" como clave de una fuente? Formato genérico
 * conservador (sin espacios, longitud plausible): sirve para avanzar al
 * siguiente campo tras pegar, nunca para validar la clave de verdad.
 */
export function keyFitsProvider(value: string): boolean {
    const key = value.trim();
    return key.length >= 12 && key.length <= 200 && /^[A-Za-z0-9._-]+$/.test(key);
}
