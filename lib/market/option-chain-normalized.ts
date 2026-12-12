/**
 * Cadena de opciones CBOE normalizada COMPLETA (bid/ask, IV, griegas, OI,
 * volumen), tras flag APAGADO por defecto. Nadie la consume todavía: este
 * módulo solo ingiere y sanea, no muestra nada ni alimenta valoración,
 * recomendaciones ni paper trading.
 *
 * Por qué existe: sanitizeCboeChain (lib/market/cboe-options.ts) descarta
 * todo salvo la última operación, que es lo correcto para valorar la demo
 * (nunca inventar una prima). Pero para ENSEÑAR opciones (qué es el spread,
 * la IV, delta/theta, la liquidez) hacen falta esos campos, y la misma
 * delayed quotes API de CBOE ya los publica en el payload que hoy tiramos.
 *
 * Honestidad / licencia (ver docs/options/private-pilot.md y la auditoría
 * equipo-1): el endpoint es público sin clave pero NO documentado como API
 * gratuita con licencia de redistribución; los precios de opciones US son
 * dato OPRA y Cboe vende la redistribución aparte. Por eso:
 * - Flag OPTIONS_CHAIN_RICH_ENABLED='1' apagado por defecto; sin él,
 *   normalizeCboeChainRich devuelve null y no se procesa nada.
 * - Cada cadena lleva procedencia y retraso declarados (>=15 min, hora de
 *   la fuente si viene, fetchedAt del llamador). Nunca "en vivo", nunca
 *   precio ejecutable: bid/ask diferidos son referencia educativa.
 * - Campo ausente o imposible => null, nunca 0 inventado. Mercado cruzado
 *   (bid > ask) => bid/ask a null y marca crossed: no se enseña un spread
 *   que no existe. IV/griegas de la fuente se etiquetan como de la fuente
 *   (modelo del exchange, no Black-Scholes europeo de options_education).
 *
 * Módulo puro y cargable con node --experimental-strip-types: sin alias `@/`,
 * sin red, sin reloj implícito (fetchedAt lo pasa el llamador).
 */
import { parseOccSymbol } from './cboe-options.ts';

/** Flag apagado por defecto: solo '1' exacto enciende la ingesta rica. */
export function optionsChainRichEnabled(env: Record<string, string | undefined> = {}): boolean {
    return (env.OPTIONS_CHAIN_RICH_ENABLED ?? '').trim() === '1';
}

export type NormalizedOptionContract = {
    underlying: string;
    expiry: string;
    callPut: 'call' | 'put';
    strike: number;
    /** Prima por acción tal cual la publica CBOE; null = sin dato, nunca 0 inventado. */
    bid: number | null;
    ask: number | null;
    bidSize: number | null;
    askSize: number | null;
    lastTradePrice: number | null;
    lastTradeTime: string | null;
    /** IV de la fuente como fracción (0.42 = 42 %); null si ausente o imposible. */
    impliedVolatility: number | null;
    /** Griegas de la fuente (modelo del exchange); delta no es probabilidad de ganar. */
    delta: number | null;
    gamma: number | null;
    thetaPerDay: number | null;
    vega: number | null;
    openInterest: number | null;
    volume: number | null;
    /** true si la fuente traía bid > ask: bid/ask van a null, no se enseña spread falso. */
    crossed: boolean;
};

export type NormalizedOptionChain = {
    provenance: {
        source: 'cboe-delayed-quotes';
        /** Retraso mínimo declarado de la fuente; el dato puede ser más viejo (fuera de sesión). */
        delayMinutesMin: 15;
        /** Epoch ms en que el llamador recibió el payload (caché incluida). */
        fetchedAt: number;
        /** Timestamp crudo de la fuente si venía y era texto; null en otro caso. */
        sourceTimestamp: string | null;
        /** Spot diferido del subyacente según la fuente; null si no venía. */
        underlyingPrice: number | null;
        disclaimer: string;
    };
    contracts: NormalizedOptionContract[];
};

const DISCLAIMER =
    'Cadena diferida de CBOE (>=15 min, puede ser de la sesión anterior fuera de horario): ' +
    'referencia educativa, no precio ejecutable ni recomendación. IV y griegas son de la fuente.';

const MAX_CHAIN_ROWS = 20_000;

function numOrNull(value: unknown, min: number, max: number): number | null {
    if (typeof value === 'string' && value.trim() === '') return null;
    const n = typeof value === 'string' ? Number(value) : value;
    if (typeof n !== 'number' || !Number.isFinite(n) || n < min || n > max) return null;
    return n;
}

const TRADE_TIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/;

/**
 * Normaliza el payload crudo de la delayed quotes API de CBOE. Devuelve null
 * si el flag está apagado o el payload no tiene la forma esperada (el
 * llamador lo trata como "sin cadena", nunca como cadena vacía real).
 * Contratos con símbolo OCC no estándar (ajustados) se descartan, igual que
 * en sanitizeCboeChain: mejor ausente que mal identificado.
 */
export function normalizeCboeChainRich(
    payload: unknown,
    fetchedAt: number,
    env: Record<string, string | undefined> = {},
): NormalizedOptionChain | null {
    if (!optionsChainRichEnabled(env)) return null;
    if (!Number.isFinite(fetchedAt)) return null;
    const data = (payload as { data?: { options?: unknown; current_price?: unknown } })?.data;
    if (!Array.isArray(data?.options)) return null;
    const rawTimestamp = (payload as { timestamp?: unknown })?.timestamp;

    const contracts: NormalizedOptionContract[] = [];
    for (const row of data.options.slice(0, MAX_CHAIN_ROWS)) {
        const r = row as Record<string, unknown>;
        const parsed = parseOccSymbol(r?.option);
        if (!parsed) continue;
        let bid = numOrNull(r.bid, 0, 1_000_000);
        let ask = numOrNull(r.ask, 0, 1_000_000);
        const crossed = bid !== null && ask !== null && bid > ask;
        if (crossed) {
            bid = null;
            ask = null;
        }
        const lastTradeTime =
            typeof r.last_trade_time === 'string' && TRADE_TIME_RE.test(r.last_trade_time)
                ? r.last_trade_time
                : null;
        contracts.push({
            underlying: parsed.underlying,
            expiry: parsed.expiry,
            callPut: parsed.callPut,
            strike: parsed.strike,
            bid,
            ask,
            bidSize: numOrNull(r.bid_size, 0, 1e9),
            askSize: numOrNull(r.ask_size, 0, 1e9),
            lastTradePrice: numOrNull(r.last_trade_price, 0, 1_000_000),
            lastTradeTime,
            // IV > 500 % o negativa: dato roto, no una volatilidad enseñable.
            impliedVolatility: numOrNull(r.iv, 0, 5),
            delta: numOrNull(r.delta, -1, 1),
            gamma: numOrNull(r.gamma, 0, 10),
            thetaPerDay: numOrNull(r.theta, -100, 100),
            vega: numOrNull(r.vega, -100, 100),
            openInterest: numOrNull(r.open_interest, 0, 1e9),
            volume: numOrNull(r.volume, 0, 1e9),
            crossed,
        });
    }
    contracts.sort(
        (a, b) =>
            a.expiry.localeCompare(b.expiry) || a.strike - b.strike || a.callPut.localeCompare(b.callPut),
    );
    return {
        provenance: {
            source: 'cboe-delayed-quotes',
            delayMinutesMin: 15,
            fetchedAt,
            sourceTimestamp: typeof rawTimestamp === 'string' ? rawTimestamp : null,
            underlyingPrice: numOrNull(data.current_price, 0, 1e7),
            disclaimer: DISCLAIMER,
        },
        contracts,
    };
}
