/**
 * Estrategias de opciones: reglas PURAS de payoff al vencimiento (sin red,
 * sin reloj, sin cotizaciones). Todo por acción; un contrato estándar cubre
 * 100 acciones (ver lib/paper-trading/options.ts).
 *
 * Honestidad de alcance:
 * - Solo el resultado AL VENCIMIENTO. Antes de vencer, el precio de una
 *   opción también depende del tiempo que queda y de la volatilidad: el
 *   gráfico no es lo que valdría la posición mañana.
 * - Sin comisiones, horquilla (spread bid/ask), impuestos ni dividendos.
 * - Las primas de los ejemplos son HIPOTÉTICAS y declaradas: nadie debe
 *   leerlas como una cotización real ni como una recomendación.
 * - Educación e investigación. Nada aquí dice qué debe hacer nadie con su
 *   dinero.
 */

export type OptionLeg = {
    kind: 'call' | 'put';
    side: 'long' | 'short';
    strike: number;
    /** Prima por acción pagada (long) o cobrada (short). Siempre >= 0. */
    premium: number;
};

export type StrategyId =
    | 'covered-call'
    | 'protective-put'
    | 'collar'
    | 'bull-call-spread'
    | 'bear-put-spread'
    | 'iron-condor';

export type Strategy = {
    id: StrategyId;
    legs: OptionLeg[];
    /** Acciones largas por cada acción cubierta por las patas (0 o 1). */
    sharesPerShare: 0 | 1;
    /** Precio medio de compra de la acción; solo si sharesPerShare = 1. */
    shareCost: number | null;
};

function positive(name: string, value: number): number {
    if (!Number.isFinite(value) || value <= 0) throw new RangeError(`${name} must be a number greater than 0`);
    return value;
}

function premium(name: string, value: number): number {
    if (!Number.isFinite(value) || value < 0) throw new RangeError(`${name} cannot be negative`);
    return value;
}

/** Acción en cartera + call vendida: cobras un «alquiler», cedes la subida sobre el strike. */
export function coveredCall(input: { shareCost: number; strike: number; premium: number }): Strategy {
    return {
        id: 'covered-call',
        sharesPerShare: 1,
        shareCost: positive('shareCost', input.shareCost),
        legs: [{ kind: 'call', side: 'short', strike: positive('strike', input.strike), premium: premium('premium', input.premium) }],
    };
}

/** Acción en cartera + put comprada: un «seguro» con franquicia (el strike) y coste (la prima). */
export function protectivePut(input: { shareCost: number; strike: number; premium: number }): Strategy {
    return {
        id: 'protective-put',
        sharesPerShare: 1,
        shareCost: positive('shareCost', input.shareCost),
        legs: [{ kind: 'put', side: 'long', strike: positive('strike', input.strike), premium: premium('premium', input.premium) }],
    };
}

/** Acción + put comprada (suelo) + call vendida (techo) que ayuda a pagar el seguro. */
export function collar(input: {
    shareCost: number;
    putStrike: number;
    putPremium: number;
    callStrike: number;
    callPremium: number;
}): Strategy {
    positive('putStrike', input.putStrike);
    positive('callStrike', input.callStrike);
    if (input.putStrike >= input.callStrike) throw new RangeError('collar: put strike must be below call strike');
    return {
        id: 'collar',
        sharesPerShare: 1,
        shareCost: positive('shareCost', input.shareCost),
        legs: [
            { kind: 'put', side: 'long', strike: input.putStrike, premium: premium('putPremium', input.putPremium) },
            { kind: 'call', side: 'short', strike: input.callStrike, premium: premium('callPremium', input.callPremium) },
        ],
    };
}

/** Comprar una call y vender otra más cara: apuesta alcista con pérdida y ganancia topadas. */
export function bullCallSpread(input: {
    longStrike: number;
    longPremium: number;
    shortStrike: number;
    shortPremium: number;
}): Strategy {
    positive('longStrike', input.longStrike);
    positive('shortStrike', input.shortStrike);
    if (input.longStrike >= input.shortStrike) throw new RangeError('bull call spread: long strike must be below short strike');
    premium('longPremium', input.longPremium);
    premium('shortPremium', input.shortPremium);
    if (input.shortPremium > input.longPremium) throw new RangeError('bull call spread: short premium cannot exceed long premium');
    return {
        id: 'bull-call-spread',
        sharesPerShare: 0,
        shareCost: null,
        legs: [
            { kind: 'call', side: 'long', strike: input.longStrike, premium: input.longPremium },
            { kind: 'call', side: 'short', strike: input.shortStrike, premium: input.shortPremium },
        ],
    };
}

/** Comprar una put y vender otra más barata: apuesta bajista (o cobertura parcial) con topes. */
export function bearPutSpread(input: {
    longStrike: number;
    longPremium: number;
    shortStrike: number;
    shortPremium: number;
}): Strategy {
    positive('longStrike', input.longStrike);
    positive('shortStrike', input.shortStrike);
    if (input.shortStrike >= input.longStrike) throw new RangeError('bear put spread: short strike must be below long strike');
    premium('longPremium', input.longPremium);
    premium('shortPremium', input.shortPremium);
    if (input.shortPremium > input.longPremium) throw new RangeError('bear put spread: short premium cannot exceed long premium');
    return {
        id: 'bear-put-spread',
        sharesPerShare: 0,
        shareCost: null,
        legs: [
            { kind: 'put', side: 'long', strike: input.longStrike, premium: input.longPremium },
            { kind: 'put', side: 'short', strike: input.shortStrike, premium: input.shortPremium },
        ],
    };
}

/**
 * Iron condor: vender un spread de puts y un spread de calls fuera del
 * dinero. Gana si el precio se queda en el pasillo; pierde (con tope) si
 * sale de él. Sin humo: la ganancia máxima es la prima neta y suele ser
 * pequeña frente a la pérdida máxima; hace falta acertar «que no pase
 * nada» una y otra vez.
 */
export function ironCondor(input: {
    longPutStrike: number;
    longPutPremium: number;
    shortPutStrike: number;
    shortPutPremium: number;
    shortCallStrike: number;
    shortCallPremium: number;
    longCallStrike: number;
    longCallPremium: number;
}): Strategy {
    const strikes = [input.longPutStrike, input.shortPutStrike, input.shortCallStrike, input.longCallStrike];
    strikes.forEach((strike, i) => positive(`strike${i}`, strike));
    if (!(strikes[0] < strikes[1] && strikes[1] < strikes[2] && strikes[2] < strikes[3])) {
        throw new RangeError('iron condor: strikes must be ordered long put < short put < short call < long call');
    }
    const legs: OptionLeg[] = [
        { kind: 'put', side: 'long', strike: input.longPutStrike, premium: premium('longPutPremium', input.longPutPremium) },
        { kind: 'put', side: 'short', strike: input.shortPutStrike, premium: premium('shortPutPremium', input.shortPutPremium) },
        { kind: 'call', side: 'short', strike: input.shortCallStrike, premium: premium('shortCallPremium', input.shortCallPremium) },
        { kind: 'call', side: 'long', strike: input.longCallStrike, premium: premium('longCallPremium', input.longCallPremium) },
    ];
    if (netDebit({ id: 'iron-condor', legs, sharesPerShare: 0, shareCost: null }) >= 0) {
        throw new RangeError('iron condor: must collect a net credit');
    }
    return { id: 'iron-condor', legs, sharesPerShare: 0, shareCost: null };
}

/** Prima neta por acción: positivo = pagas, negativo = cobras. */
export function netDebit(strategy: Strategy): number {
    return strategy.legs.reduce((sum, leg) => sum + (leg.side === 'long' ? leg.premium : -leg.premium), 0);
}

function legPayoff(leg: OptionLeg, spotAtExpiry: number): number {
    const intrinsic = leg.kind === 'call' ? Math.max(spotAtExpiry - leg.strike, 0) : Math.max(leg.strike - spotAtExpiry, 0);
    return leg.side === 'long' ? intrinsic - leg.premium : leg.premium - intrinsic;
}

/** Resultado por acción al vencimiento (acción incluida si la estrategia la lleva). */
export function payoffPerShare(strategy: Strategy, spotAtExpiry: number): number {
    if (!Number.isFinite(spotAtExpiry) || spotAtExpiry < 0) throw new RangeError('spot at expiry cannot be negative');
    const stock = strategy.sharesPerShare === 1 && strategy.shareCost !== null ? spotAtExpiry - strategy.shareCost : 0;
    return stock + strategy.legs.reduce((sum, leg) => sum + legPayoff(leg, spotAtExpiry), 0);
}

export type StrategyAnalysis = {
    /** Ganancia máxima por acción, o 'unlimited' si crece sin tope con el precio. */
    maxGainPerShare: number | 'unlimited';
    /** Pérdida máxima por acción como importe positivo, o 'unlimited'. */
    maxLossPerShare: number | 'unlimited';
    /** Precios al vencimiento donde el resultado es cero, de menor a mayor. */
    breakevens: number[];
    netDebitPerShare: number;
};

/**
 * Análisis exacto: el payoff es lineal a trozos con quiebros en los strikes,
 * así que máximos, mínimos y equilibrios salen de los quiebros y de la
 * pendiente más allá del último strike (nada de muestreo aproximado).
 */
export function analyzeStrategy(strategy: Strategy): StrategyAnalysis {
    const breaks = [0, ...strategy.legs.map((leg) => leg.strike)].sort((a, b) => a - b);
    const unique = [...new Set(breaks)];
    // Pendiente cuando el precio tiende a infinito: la acción suma 1, cada
    // call comprada suma 1 y cada call vendida resta 1; las puts valen 0.
    const tailSlope =
        strategy.sharesPerShare +
        strategy.legs.reduce((sum, leg) => sum + (leg.kind === 'call' ? (leg.side === 'long' ? 1 : -1) : 0), 0);
    const values = unique.map((spot) => payoffPerShare(strategy, spot));

    const maxGainPerShare: number | 'unlimited' = tailSlope > 0 ? 'unlimited' : Math.max(...values);
    const minValue = tailSlope < 0 ? Number.NEGATIVE_INFINITY : Math.min(...values);
    const maxLossPerShare: number | 'unlimited' = minValue === Number.NEGATIVE_INFINITY ? 'unlimited' : Math.max(0, -minValue);

    const breakevens: number[] = [];
    const pushRoot = (root: number) => {
        if (root >= 0 && !breakevens.some((known) => Math.abs(known - root) < 1e-9)) breakevens.push(root);
    };
    for (let i = 0; i < unique.length - 1; i += 1) {
        const [x0, x1] = [unique[i], unique[i + 1]];
        const [y0, y1] = [values[i], values[i + 1]];
        if (y0 === 0) pushRoot(x0);
        if (y0 !== y1 && ((y0 < 0 && y1 > 0) || (y0 > 0 && y1 < 0))) {
            pushRoot(x0 + ((0 - y0) * (x1 - x0)) / (y1 - y0));
        }
    }
    const lastX = unique[unique.length - 1];
    const lastY = values[values.length - 1];
    if (lastY === 0) pushRoot(lastX);
    if (tailSlope !== 0) {
        const root = lastX - lastY / tailSlope;
        if (root > lastX) pushRoot(root);
    }
    return { maxGainPerShare, maxLossPerShare, breakevens: breakevens.sort((a, b) => a - b), netDebitPerShare: netDebit(strategy) };
}

/**
 * Supuestos HIPOTÉTICOS para conectar con una posición real cuando no hay
 * cadena de opciones fiable a mano. Se declaran en pantalla tal cual: no
 * son cotizaciones, no salen de ningún mercado y no recomiendan nada.
 */
export const HYPOTHETICAL_TERMS = {
    /** Strike de la put protectora: 10 % por debajo del precio actual. */
    putStrikeRatio: 0.9,
    /** Prima hipotética de esa put: 2 % del precio actual, por acción. */
    putPremiumRatio: 0.02,
    /** Strike de la call cubierta: 10 % por encima del precio actual. */
    callStrikeRatio: 1.1,
    /** Prima hipotética de esa call: 1,5 % del precio actual, por acción. */
    callPremiumRatio: 0.015,
} as const;

export type HoldingScenarioRow = {
    movePercent: number;
    expiryPrice: number;
    /** Resultado total de la posición (frente a su precio medio) sin opciones. */
    stockOnlyPnl: number;
    /** Con put protectora sobre las acciones cubiertas por contratos enteros. */
    withPutPnl: number;
    /** Con covered call sobre las acciones cubiertas por contratos enteros. */
    withCallPnl: number;
};

export type HoldingScenarios = {
    contracts: number;
    coveredShares: number;
    uncoveredShares: number;
    put: { strike: number; premiumPerShare: number; totalPremium: number };
    call: { strike: number; premiumPerShare: number; totalPremium: number };
    rows: HoldingScenarioRow[];
    /** Resultado con put si la acción valiera 0 al vencimiento (el suelo, con las acciones sin cubrir incluidas). */
    putFloorPnl: number;
    /** Resultado con covered call si el precio queda en el strike o por encima (el techo). */
    callCapPnl: number;
};

const round2 = (value: number) => Math.round(value * 100) / 100;

/**
 * Qué significaría, en euros/dólares de TU posición, una put protectora o
 * una covered call con los términos hipotéticos declarados. Un contrato
 * cubre 100 acciones: si tienes 250, dos contratos cubren 200 y 50 quedan
 * fuera; eso se muestra, no se esconde. Resultado frente al precio medio
 * de compra, al vencimiento, sin comisiones ni impuestos.
 */
export function holdingOptionScenarios(
    holding: { quantity: number; avgPrice: number; currentPrice: number },
    movesPercent: readonly number[] = [-30, -10, 0, 10, 30],
): HoldingScenarios {
    positive('quantity', holding.quantity);
    positive('avgPrice', holding.avgPrice);
    positive('currentPrice', holding.currentPrice);
    const contracts = Math.floor(holding.quantity / 100);
    const coveredShares = contracts * 100;
    const put = {
        strike: round2(holding.currentPrice * HYPOTHETICAL_TERMS.putStrikeRatio),
        premiumPerShare: round2(holding.currentPrice * HYPOTHETICAL_TERMS.putPremiumRatio),
        totalPremium: 0,
    };
    put.totalPremium = round2(put.premiumPerShare * coveredShares);
    const call = {
        strike: round2(holding.currentPrice * HYPOTHETICAL_TERMS.callStrikeRatio),
        premiumPerShare: round2(holding.currentPrice * HYPOTHETICAL_TERMS.callPremiumRatio),
        totalPremium: 0,
    };
    call.totalPremium = round2(call.premiumPerShare * coveredShares);

    const pnlAt = (expiryPrice: number) => {
        const stockOnlyPnl = holding.quantity * (expiryPrice - holding.avgPrice);
        return {
            stockOnlyPnl,
            withPutPnl: stockOnlyPnl + coveredShares * (Math.max(put.strike - expiryPrice, 0) - put.premiumPerShare),
            withCallPnl: stockOnlyPnl + coveredShares * (call.premiumPerShare - Math.max(expiryPrice - call.strike, 0)),
        };
    };
    const rows = movesPercent.map((movePercent) => {
        const expiryPrice = round2(holding.currentPrice * (1 + movePercent / 100));
        return { movePercent, expiryPrice, ...pnlAt(expiryPrice) };
    });
    return {
        contracts,
        coveredShares,
        uncoveredShares: holding.quantity - coveredShares,
        put,
        call,
        rows,
        putFloorPnl: pnlAt(0).withPutPnl,
        callCapPnl: pnlAt(call.strike).withCallPnl,
    };
}

/** Ejemplo grabado y declarado para cuando no hay posición o dato fiable. */
export const RECORDED_EXAMPLE_HOLDING = {
    symbol: 'DEMO',
    quantity: 250,
    avgPrice: 80,
    currentPrice: 100,
    currency: 'USD',
} as const;
