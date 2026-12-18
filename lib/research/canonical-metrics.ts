import { convertWithPortfolioFx, sameTargetUnit } from '@/lib/analyst-target-currency';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import type { AnalystTargets } from '@/lib/research/analyst-targets';
import { researchMoneyUnit } from '@/lib/research/monetary-unit';
import type { ResearchTtm, ResearchTtmMetric } from '@/lib/research/ttm-display';

/**
 * Métricas canónicas de la ficha (auditoría 6, hallazgo 5; auditoría 7,
 * puntos 7, 8, 10 y 11).
 *
 * Problema: la misma métrica se calculaba en varios sitios con entradas
 * distintas y la ficha mostraba cifras que no cuadraban entre pantallas
 * (PER 13,2x en Vistazo frente a 14,1x en la tesis; BPA 9,52 US$ frente a
 * 7,91 US$ TTM; tres objetivos de analistas distintos; tres ROIC distintos;
 * tres crecimientos implícitos; dos rentabilidades a 1 año; tres deudas
 * netas; dos recuentos de versiones de tesis; precio vivo por debajo del
 * mínimo de 52 semanas declarado).
 *
 * Regla: UNA sola definición por métrica, en este módulo, y todas las
 * pantallas (Vistazo/Resumen, Tesis, Finanzas, Valoración, Comparables)
 * usan estas funciones sobre las MISMAS entradas. Nada de cómputos locales
 * duplicados que diverjan y nada de valores hard-codeados por símbolo.
 *
 * Definiciones canónicas (el contrato; el backend debe cumplirlas donde el
 * cálculo vive allí):
 * - PER = precio vivo / BPA TTM. El BPA TTM es el de los hechos canónicos
 *   de Finanzas; nunca el BPA de otro periodo ni el PER que trae Yahoo.
 * - BPA TTM = beneficio por acción de los últimos 12 meses (hechos
 *   canónicos). Un solo valor en toda la ficha.
 * - Objetivo de analistas = MEDIA del consenso (un solo valor en toda la
 *   ficha), con divisa y fecha. La mediana, el mínimo y el máximo
 *   son detalle del panel de analistas, no un segundo «objetivo».
 * - ROIC = NOPAT / capital invertido medio. Una sola definición; las
 *   pantallas no recalculan ROIC con otro numerador o denominador.
 * - Crecimiento implícito = DCF inverso (crecimiento que descuenta el
 *   precio actual). Un solo método; el DCF estándar y el DCF inverso son
 *   dos lecturas distintas y se rotulan como tales, nunca se mezclan.
 * - Rentabilidad a 1 año = (precio hoy / precio hace 365 días) − 1, sobre
 *   cierres ajustados. Una sola ventana.
 * - Deuda neta = deuda total − caja y equivalentes − inversiones a corto
 *   plazo, de UNA sola fuente (la elegida por el backend) y con la etiqueta
 *   de fuente visible. Una afirmación de deuda neta sin fuente no se
 *   muestra.
 * - Versiones de tesis = recuento de `thesis_versions` de la empresa en
 *   una sola consulta; cabecera e historial leen el mismo número.
 * - Rango de 52 semanas = mínimo y máximo de los cierres del último año
 *   incluyendo el precio vivo: un precio vigente por debajo del mínimo
 *   declarado significa rango desactualizado, nunca un rango que lo excluya.
 * - Rentabilidad por dividendo = dividendo anual por acción / precio
 *   vigente, con una sola fuente de DPS. Payout = DPS / BPA TTM con el
 *   MISMO BPA canónico de este módulo.
 *
 * Todas las funciones devuelven `null` cuando falta una entrada: sin dato
 * no se pinta nada, nunca una cifra inventada ni un 0.
 */

export type CanonicalSource = {
  /** Etiqueta de la fuente tal como se muestra (p. ej. «Yahoo Finance (no oficial)», «SEC»). */
  provider: string;
  /** Fecha de la lectura, ISO, si se conoce. */
  asOf?: string | null;
};

const finite = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value);

/** Entrada válida para un cociente: número finito y estrictamente positivo. */
function positive(value: unknown): value is number {
  return finite(value) && (value as number) > 0;
}

/**
 * Base ADR del listado (A19): ordinarias por ADR cuando el precio cotiza
 * por ADR y el BPA de los hechos es por ordinaria (la base que ya usan
 * screener, Cerebro, motores y watchlist). Sin dividir por el ratio, el
 * PER y el payout de la ficha salían N veces inflados frente al screener
 * (BABA x8, TSM x5, TM x10). `undefined` = sin información ADR (p. ej.
 * key-stats no cargó): se asume acción ordinaria, como hasta ahora.
 * `'unknown'` = ADR marcado sin ratio válido: no hay PER/payout, nunca el
 * múltiplo inflado.
 */
export type AdrBasis = number | 'unknown' | undefined;

export function adrBasis(
  keyStats: { adr_ratio?: number | null; adr_ratio_unknown?: boolean } | null | undefined,
): AdrBasis {
  if (!keyStats) return undefined;
  if (keyStats.adr_ratio_unknown) return 'unknown';
  return positive(keyStats.adr_ratio) ? keyStats.adr_ratio : undefined;
}

function adrDivisor(adr: AdrBasis): number | null {
  if (adr === 'unknown') return null;
  return positive(adr) ? adr : 1;
}

/** A plain recognized currency or subunit, not an arbitrary three-letter token. */
function isDeclaredCanonicalCurrency(currency: string): boolean {
  const unit = researchMoneyUnit(currency);
  return unit?.form === 'amount' && unit.kind !== 'unverified';
}

/**
 * PER canónico = precio vivo / BPA TTM.
 * `price` es la cotización viva de la cabecera; `epsTtm`, el BPA TTM de
 * los hechos canónicos. Con BPA <= 0 o sin precio no hay PER (pérdidas o
 * sin dato), no un PER negativo ni inventado. Con ADR, el precio por ADR
 * se pasa a precio por ordinaria (precio / ratio) antes de dividir.
 */
export function canonicalPer(
  quote: { price: number; currency: string } | null,
  epsTtm: { value: number; currency: string } | null,
  adr?: AdrBasis,
): number | null {
  const divisor = adrDivisor(adr);
  if (divisor === null || !quote || !epsTtm || !positive(quote.price) || !positive(epsTtm.value) || epsTtm.value > 1_000_000) return null;
  if (!isDeclaredCanonicalCurrency(quote.currency) || !isDeclaredCanonicalCurrency(epsTtm.currency)) return null;
  const quoteUnit = chartPriceUnit(quote.currency);
  const epsUnit = chartPriceUnit(epsTtm.currency);
  // Same as the backend's LSE PER: GBP/share and a declared pence quote
  // describe the same currency. Divide the price by 100, with no FX rate.
  const price = sameTargetUnit(quote.currency, epsTtm.currency) ? quote.price
    : quoteUnit?.currency === 'GBP' && quoteUnit.divisor === 100 && epsUnit?.currency === 'GBP' && epsUnit.divisor === 1
      ? convertWithPortfolioFx(quote.price, quote.currency, epsTtm.currency, null, null)
      : null;
  return positive(price) ? price / divisor / epsTtm.value : null;
}

/** A canonical amount, period and provenance all come from the same usable fact. */
function canonicalEpsTtmMetric(ttm: ResearchTtm | null | undefined): {
  value: number;
  currency: string;
  period_end: string;
  provenance: ResearchTtmMetric['provenance'];
} | null {
  const candidates = (ttm?.metrics ?? []).filter((metric) => metric.metric === 'eps_diluted' && metric.basis === 'TTM');
  const eps = candidates[0];
  if (!eps || eps.provenance === 'SIN_DATOS' || !eps.period_end) return null;
  // Duplicados TTM que discrepan en valor/periodo/divisa: no se elige el
  // primero en silencio; sin una única fuente coherente, N/D honesto.
  const key = (m: ResearchTtmMetric) => `${m.value}|${m.period_end}|${m.unit}|${m.provenance}`;
  if (candidates.some((m) => key(m) !== key(eps))) return null;
  const currency = /^([A-Za-z]{3})\/shares?$/.exec(eps.unit?.trim() ?? '')?.[1];
  if (!currency || !isDeclaredCanonicalCurrency(currency)) return null;
  const value = typeof eps.value === 'string' && eps.value.trim() ? Number(eps.value) : eps.value;
  // Mismo techo de absurdo que la auditoría de hechos: >1 M por acción es
  // un total/recuento con la unidad cambiada, no un BPA para PER/payout.
  return finite(value) && Math.abs(value) <= 1_000_000
    ? { value, currency, period_end: eps.period_end, provenance: eps.provenance } : null;
}

/** Only the canonical diluted trailing fact, without an FY/quarter or unit guess. */
export function canonicalEpsTtm(ttm: ResearchTtm | null | undefined): { value: number; currency: string } | null {
  const eps = canonicalEpsTtmMetric(ttm);
  return eps ? { value: eps.value, currency: eps.currency } : null;
}

/**
 * Cierre del periodo del BPA TTM canónico (el mismo hecho que canonicalEpsTtm).
 * Es la fecha que fecha el PER canónico: sin ella no hay PER, así que la fila
 * de Vistazo nunca muestra un PER sin fecha. null si no hay BPA canónico.
 */
export function canonicalEpsTtmPeriodEnd(ttm: ResearchTtm | null | undefined): string | null {
  return canonicalEpsTtmMetric(ttm)?.period_end ?? null;
}

/**
 * Procedencia del BPA TTM canónico (el mismo hecho que canonicalEpsTtm):
 * OFICIAL o INFERIDO (SIN_DATOS ya queda excluido). Sin ella, un PER o un
 * payout calculados con BPA inferido se pintaban igual que con BPA oficial
 * (A15-6) y la fila «BPA (TTM)» no declaraba procedencia ni fecha, a
 * diferencia del panel TTM. null si no hay BPA canónico.
 */
export function canonicalEpsTtmProvenance(
  ttm: ResearchTtm | null | undefined,
): 'OFICIAL' | 'INFERIDO' | null {
  const provenance = canonicalEpsTtmMetric(ttm)?.provenance;
  return provenance === 'OFICIAL' || provenance === 'INFERIDO' ? provenance : null;
}

/**
 * Objetivo de analistas canónico: la MEDIA del consenso, con la divisa y fecha devueltas por el proveedor. Es el único «objetivo» que se muestra como cifra
 * única en Vistazo, Valoración, Cartera y Watchlist; la mediana y el rango
 * bajo/alto solo aparecen como detalle dentro del panel de analistas.
 */
export function canonicalAnalystTarget(
  targets: AnalystTargets | null | undefined,
): { value: number; currency: string; fetchedAt: number } | null {
  if (targets?.status !== 'available' || !positive(targets.consensus?.mean)
    || !targets.currency || !chartPriceUnit(targets.currency)) return null;
  return { value: targets.consensus.mean, currency: targets.currency, fetchedAt: targets.fetched_at };
}

/** Rango de 52 semanas tal como lo devuelve KeyStats. */
export type Range52wInput = {
  low: number;
  high: number;
  /** Nº de sesiones de cierre que forman el rango, si se conoce. */
  sessions?: number | null;
};

/**
 * Rango de 52 semanas canónico: el rango guardado ampliado con el precio
 * vivo. Si el precio vivo está por debajo del mínimo declarado (o por
 * encima del máximo), el rango lo incluye: el rango describe el año hasta
 * ahora mismo, no hasta el último cierre guardado. `extended` dice si el
 * precio vivo movió alguno de los extremos.
 */
export function canonical52WeekRange(
  range: Range52wInput | null | undefined,
  livePrice: unknown,
  rangeCurrency: string | null | undefined,
  quoteCurrency: string | null | undefined,
): { low: number; high: number; extended: boolean } | null {
  if (!range || !finite(range.low) || !finite(range.high) || range.low > range.high) return null;
  if (!positive(livePrice) || !sameTargetUnit(rangeCurrency, quoteCurrency)) {
    return { low: range.low, high: range.high, extended: false };
  }
  const price = livePrice as number;
  return {
    low: Math.min(range.low, price),
    high: Math.max(range.high, price),
    extended: price < range.low || price > range.high,
  };
}

/**
 * Deuda neta canónica = deuda total − caja y equivalentes − inversiones a
 * corto plazo. Las TRES partidas deben venir de la MISMA fuente y del
 * MISMO ejercicio; mezclar SEC con FMP es lo que daba −2,14 mil M US$,
 * +807 M US$ y −54,09 mil M US$ para el mismo FY2026. Sin fuente, null.
 */
export function canonicalNetDebt(input: {
  totalDebt: unknown;
  cashAndEquivalents: unknown;
  shortTermInvestments?: unknown;
  source?: CanonicalSource | null;
}): { value: number; source: CanonicalSource } | null {
  const { totalDebt, cashAndEquivalents, shortTermInvestments, source } = input;
  if (!source?.provider.trim() || !finite(totalDebt) || !finite(cashAndEquivalents) || !finite(shortTermInvestments)) return null;
  return {
    value: totalDebt - cashAndEquivalents - shortTermInvestments,
    source,
  };
}

/**
 * ROIC canónico = NOPAT / capital invertido medio. Una sola definición:
 * el numerador es el beneficio operativo después de impuestos y el
 * denominador el capital invertido medio del periodo, ambos del mismo
 * ejercicio y de la misma fuente.
 */
export function canonicalRoic(nopat: unknown, avgInvestedCapital: unknown): number | null {
  if (!finite(nopat) || !positive(avgInvestedCapital)) return null;
  return (nopat as number) / (avgInvestedCapital as number);
}

/**
 * Rentabilidad a 1 año canónica = precio hoy / precio hace 365 días − 1,
 * sobre cierres ajustados por splits y dividendos. Una sola ventana: 365
 * días naturales, no año natural ni 12 meses de sesiones.
 */
export function canonicalOneYearReturn(priceNow: unknown, priceOneYearAgo: unknown): number | null {
  if (!positive(priceNow) || !positive(priceOneYearAgo)) return null;
  return (priceNow as number) / (priceOneYearAgo as number) - 1;
}

/**
 * Rentabilidad por dividendo canónica = dividendo anual por acción /
 * precio vigente. Una sola fuente de DPS (el dividendo anual declarado);
 * el rendimiento que trae Yahoo es un dato de otra fecha y otro precio y
 * no se mezcla con este.
 */
export function canonicalDividendYield(dividendPerShare: unknown, price: unknown): number | null {
  if (!positive(dividendPerShare) || !positive(price)) return null;
  return (dividendPerShare as number) / (price as number);
}

/**
 * Payout canónico = dividendo anual por acción / BPA TTM, con el MISMO
 * BPA canónico que alimenta el PER. Un payout que no reconcilia con
 * ninguno de los dos BPA es síntoma de mezclar BPA de periodos distintos.
 * Con ADR, el DPS cotizado es por ADR y el BPA por ordinaria: DPS / ratio
 * antes de dividir, o el payout sale N veces inflado (A19).
 */
export function canonicalPayout(dividendPerShare: unknown, epsTtm: unknown, adr?: AdrBasis): number | null {
  const divisor = adrDivisor(adr);
  if (divisor === null || !positive(dividendPerShare) || !finite(epsTtm) || (epsTtm as number) <= 0 || (epsTtm as number) > 1_000_000) return null;
  return (dividendPerShare as number) / divisor / (epsTtm as number);
}
