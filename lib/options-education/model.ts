/**
 * Modelo educativo de opciones: funciones PURAS (sin red, sin reloj, sin BD).
 *
 * Todo es un EJEMPLO didáctico con cifras hipotéticas: nada aquí es una
 * cotización ni una recomendación. El valor «hoy» usa Black-Scholes europeo
 * sin dividendos; las opciones americanas reales, el spread, las comisiones
 * y los impuestos quedan fuera y se declaran en la interfaz.
 *
 * Referencia de validación (Hull, «Options, Futures and Other Derivatives»,
 * ejemplo clásico): S=42, K=40, r=10 %, T=0,5 años, σ=20 % →
 * call ≈ 4,76 y put ≈ 0,81. Los tests fijan esos valores.
 */

export type OptionKind = 'call' | 'put';
export type OptionSide = 'long' | 'short';

export type PayoffInput = {
  kind: OptionKind;
  side: OptionSide;
  /** Precio de ejercicio (strike), por acción. */
  strike: number;
  /** Prima pagada (long) o cobrada (short), por acción. */
  premium: number;
};

/** Valor intrínseco por acción al vencimiento (>= 0). */
export function intrinsicPerShare(kind: OptionKind, strike: number, spotAtExpiry: number): number {
  return kind === 'call' ? Math.max(spotAtExpiry - strike, 0) : Math.max(strike - spotAtExpiry, 0);
}

/**
 * Ganancia/pérdida por acción AL VENCIMIENTO, sin comisiones ni impuestos.
 * Long: intrínseco − prima. Short: prima − intrínseco.
 */
export function payoffPerShare(input: PayoffInput, spotAtExpiry: number): number {
  const intrinsic = intrinsicPerShare(input.kind, input.strike, spotAtExpiry);
  return input.side === 'long' ? intrinsic - input.premium : input.premium - intrinsic;
}

/** Precio del subyacente al vencimiento donde el resultado es cero. */
export function breakEven(input: PayoffInput): number {
  return input.kind === 'call' ? input.strike + input.premium : input.strike - input.premium;
}

/**
 * Pérdida máxima por acción (número positivo). Infinity en la call vendida
 * sin cobertura: el subyacente puede subir sin techo.
 */
export function maxLossPerShare(input: PayoffInput): number {
  if (input.side === 'long') return input.premium;
  return input.kind === 'call' ? Infinity : input.strike - input.premium;
}

/** Ganancia máxima por acción. Infinity en la call comprada. */
export function maxGainPerShare(input: PayoffInput): number {
  if (input.side === 'short') return input.premium;
  return input.kind === 'call' ? Infinity : input.strike - input.premium;
}

export type BlackScholesInput = {
  kind: OptionKind;
  /** Precio actual del subyacente (ejemplo). */
  spot: number;
  strike: number;
  /** Días hasta el vencimiento (>= 0). */
  daysToExpiry: number;
  /** Volatilidad implícita anual en tanto por uno (0,30 = 30 %). */
  impliedVol: number;
  /** Tipo libre de riesgo anual; 0 por defecto en el ejemplo. */
  rate?: number;
};

export type BlackScholesResult = {
  /** Valor teórico por acción según el modelo (no es una cotización). */
  price: number;
  /** Cuánto se mueve el valor si el subyacente se mueve 1. */
  delta: number;
  /** Cuánto cambia delta si el subyacente se mueve 1. */
  gamma: number;
  /** Cuánto valor se pierde por cada día que pasa (suele ser negativo). */
  thetaPerDay: number;
  /** Cuánto se mueve el valor si la IV sube 1 punto porcentual. */
  vegaPerPoint: number;
};

/** CDF normal estándar (aproximación de Abramowitz-Stegun 7.1.26 vía erf). */
function normCdf(x: number): number {
  const t = 1 / (1 + 0.2316419 * Math.abs(x));
  const poly = t * (0.319381530 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  const upper = 1 - normPdf(x) * poly;
  return x >= 0 ? upper : 1 - upper;
}

function normPdf(x: number): number {
  return Math.exp(-(x * x) / 2) / Math.sqrt(2 * Math.PI);
}

/**
 * Black-Scholes europeo sin dividendos. Con 0 días o IV 0 devuelve el valor
 * intrínseco y griegas degeneradas (delta 0/±1, resto 0): al vencer ya no
 * hay valor temporal que perder.
 */
export function blackScholes(input: BlackScholesInput): BlackScholesResult {
  const { kind, spot, strike, daysToExpiry, impliedVol, rate = 0 } = input;
  const intrinsic = intrinsicPerShare(kind, strike, spot);
  const years = daysToExpiry / 365;
  if (years <= 0 || impliedVol <= 0 || spot <= 0 || strike <= 0) {
    const inTheMoney = intrinsic > 0;
    return {
      price: intrinsic,
      delta: inTheMoney ? (kind === 'call' ? 1 : -1) : 0,
      gamma: 0,
      thetaPerDay: 0,
      vegaPerPoint: 0,
    };
  }
  const sqrtT = Math.sqrt(years);
  const d1 = (Math.log(spot / strike) + (rate + (impliedVol * impliedVol) / 2) * years) / (impliedVol * sqrtT);
  const d2 = d1 - impliedVol * sqrtT;
  const discount = Math.exp(-rate * years);
  const price =
    kind === 'call'
      ? spot * normCdf(d1) - strike * discount * normCdf(d2)
      : strike * discount * normCdf(-d2) - spot * normCdf(-d1);
  const delta = kind === 'call' ? normCdf(d1) : normCdf(d1) - 1;
  const gamma = normPdf(d1) / (spot * impliedVol * sqrtT);
  const thetaCommon = -(spot * normPdf(d1) * impliedVol) / (2 * sqrtT);
  const thetaPerYear =
    kind === 'call'
      ? thetaCommon - rate * strike * discount * normCdf(d2)
      : thetaCommon + rate * strike * discount * normCdf(-d2);
  const vegaPerPoint = (spot * normPdf(d1) * sqrtT) / 100;
  return { price, delta, gamma, thetaPerDay: thetaPerYear / 365, vegaPerPoint };
}
