/**
 * Decision de la frase "tu cartera en una linea" de /inicio (F38).
 *
 * La frase se deriva SOLO del resumen de cartera. Antes se calculaba en el
 * efecto despues del waterfall de oportunidades (DCF de 6 simbolos), asi que
 * durante segundos la tarjeta mostraba "Todavia no tienes posiciones" con la
 * cartera ya cargada al lado. Al ser una funcion pura del resumen, el texto
 * no puede desacoplarse del dato.
 *
 * Sin base de coste no hay frase de movimiento (F17): un "0,00%" seria
 * inventado. Vacio no es cero: sin posiciones la tarjeta pide anadir la
 * primera inversion, no pinta una rentabilidad.
 */
export interface PortfolioInsightHolding {
    readonly symbol: string;
    readonly cost: number | null;
    readonly gain: number | null;
    readonly gainPercent: number | null;
    readonly fxMissing?: boolean;
    /** Sin cotización real: la plusvalía es desconocida (A3). */
    readonly quoteMissing?: boolean;
    /** `last_sell`: la venta ejecutada es marca observable para la FILA
     *  (etiquetada como estimación); NINGÚN agregado la incluye porque no
     *  es un precio verificable (IAW-06). */
    readonly pnlBasis?: 'last_sell' | null;
    /** Coste IBKR pendiente de revisión: no es base de coste fiable. */
    readonly costReviewMessage?: string | null;
    /** Cantidad: 0 = fila cerrada, no es posición (fuera del cálculo y del parcial). */
    readonly quantity?: number | null;
    /** Valoración en suspenso: su G/P no es señal aunque traiga coste. */
    readonly valuationHold?: unknown;
}

export interface PortfolioInsightSummary {
    readonly holdings: readonly PortfolioInsightHolding[];
}

export type PortfolioInsight =
    | { readonly kind: 'empty' }
    | { readonly kind: 'no-cost-basis' }
    | {
          readonly kind: 'movement';
          readonly direction: 'up' | 'down';
          readonly totalPercent: number;
          /** Ganancia canónica de las filas con coste (misma base que totalPercent). */
          readonly totalGain: number;
          readonly topSymbol: string;
          readonly topGainPercent: number;
          /** true si alguna posicion quedo fuera del calculo (sin base de
           *  coste o sin FX): el porcentaje cubre solo una parte de la
           *  cartera y la frase debe decirlo, no presentarlo como global. */
          readonly partial: boolean;
      };

export function buildPortfolioInsight(summary: PortfolioInsightSummary | null | undefined): PortfolioInsight {
    if (!summary) return { kind: 'empty' };
    // Filas cerradas (cantidad 0) no son posiciones: ni cuentan como cartera
    // ni convierten el movimiento en «parcial».
    const abiertas = summary.holdings.filter(
        (h) => h.quantity === undefined || h.quantity === null
            || (Number.isFinite(h.quantity) && h.quantity !== 0),
    );
    if (abiertas.length === 0) return { kind: 'empty' };
    const conCoste = abiertas.filter(
        (h): h is PortfolioInsightHolding & { cost: number; gain: number; gainPercent: number } =>
            h.cost !== null && Number.isFinite(h.cost) && h.cost > 0
            && h.gain !== null && Number.isFinite(h.gain)
            && h.gainPercent !== null && Number.isFinite(h.gainPercent)
            && !h.fxMissing && !h.quoteMissing && !h.costReviewMessage && !h.valuationHold,
    );
    if (conCoste.length === 0) return { kind: 'no-cost-basis' };
    const topMover = conCoste.reduce((a, b) => (Math.abs(b.gainPercent) > Math.abs(a.gainPercent) ? b : a));
    const costeTotal = conCoste.reduce((sum, h) => sum + h.cost, 0);
    const gananciaTotal = conCoste.reduce((sum, h) => sum + h.gain, 0);
    const totalPercent = (gananciaTotal / costeTotal) * 100;
    return {
        kind: 'movement',
        direction: totalPercent >= 0 ? 'up' : 'down',
        totalPercent,
        totalGain: gananciaTotal,
        topSymbol: topMover.symbol,
        topGainPercent: topMover.gainPercent,
        partial: conCoste.length < abiertas.length,
    };
}

/**
 * Hay base de coste conocida en al menos una posicion (coste > 0 y FX resuelto).
 * Sin ella, coste total, ganancia y rendimiento son N/D: un "0,00 EUR" o un
 * "+0,00 %" se leeria como dato real y es solo ausencia de base (F2).
 */
export function hasCostBasis(summary: PortfolioInsightSummary | null | undefined): boolean {
    return buildPortfolioInsight(summary).kind === 'movement';
}

/**
 * Regla canónica ÚNICA de «G/P y rendimiento mostrables» para Inicio y
 * Cartera (A21, cifra a cifra): se muestra la cifra parcial —calculada solo
 * sobre las posiciones valoradas, con la exclusión declarada— en cuanto hay
 * al menos una posición con base de coste válida. Una posición con el coste
 * en revisión queda FUERA del cálculo (su coste llega como null), pero
 * no convierte en N/D la ganancia de las demás: Cartera pintaba N/D e Inicio
 * el porcentaje parcial sobre el MISMO resumen. N/D solo sin ninguna
 * posición valorada. Todas las superficies deben usar esta función, nunca
 * una copia local de la condición.
 */
export function portfolioGainDisplay(summary: PortfolioInsightSummary | null | undefined): {
    displayable: boolean;
    /** true si alguna posición quedó fuera del cálculo parcial. */
    partial: boolean;
} {
    const insight = buildPortfolioInsight(summary);
    return insight.kind === 'movement'
        ? { displayable: true, partial: insight.partial }
        : { displayable: false, partial: false };
}
