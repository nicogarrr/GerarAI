/**
 * Riesgo medido sobre el patrimonio NETO (bruto + caja − deuda), no
 * sobre el valor bruto de las posiciones.
 *
 * Auditoría 2026-12-15: con deuda de margen, la mayor posición salía
 * como «61,2 % de tu cartera» cuando era ~106 % del patrimonio neto,
 * y la exposición bruta ~173 % del neto no aparecía en ninguna
 * pantalla. El reparto entre posiciones (suma 100 %) sigue siendo
 * útil para comparar empresas entre sí, pero lo que se puede perder
 * es el neto: concentración y escenarios se miden contra él.
 *
 * Misma aritmética que el backend (data-engine
 * app/valuation/portfolio_risk.py): escenarios uniformes −20 %/−40 %
 * sobre el valor firmado de las posiciones (la deuda no cae con el
 * mercado) y caída uniforme que anula el neto. Sin neto positivo los
 * ratios son null: un porcentaje sobre un neto negativo o cero no
 * significa nada y no se pinta.
 *
 * Distancia a margin call, buffer de mantenimiento y coste anual del
 * margen NO se calculan aquí: GerarAI no recibe del bróker el
 * requisito de mantenimiento ni el tipo de interés, y estimarlos con
 * un porcentaje inventado sería fingir un dato. La UI lo declara una
 * sola vez como N/D con el motivo.
 */

export type NetRiskScenario = {
    /** Choque uniforme sobre las posiciones, como ratio (−0,2 = −20 %). */
    shockPct: number;
    /** Variación del patrimonio neto en divisa base. */
    deltaValue: number;
    /** Patrimonio neto tras el choque. */
    netAfter: number;
    /** Variación del neto como ratio sobre el neto actual (null sin neto positivo). */
    netChangePct: number | null;
};

export type NetRisk = {
    /** Patrimonio neto usado como denominador. */
    netValue: number;
    /** Valor bruto de las posiciones valoradas. */
    equityValue: number;
    /** Deuda de margen (>= 0). */
    marginDebt: number;
    /** true si hay deuda: los pesos brutos esconden apalancamiento. */
    leveraged: boolean;
    /** Exposición bruta / neto (ratio); null sin neto positivo. */
    grossExposurePctNet: number | null;
    /** Deuda / neto (ratio); null sin neto positivo. */
    debtPctNet: number | null;
    scenarios: NetRiskScenario[];
    /**
     * Caída uniforme que anula el patrimonio neto (ratio negativo).
     * Es distancia a cero, NO distancia a margin call: el bróker
     * exige mantenimiento antes de llegar ahí.
     */
    wipeoutShockPct: number | null;
};

function finite(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export const NET_RISK_SHOCKS = [-0.2, -0.4] as const;

export function netRisk(input: {
    equityValue: number | null | undefined;
    /**
     * Exposición bruta Σ|posición| del motor (summary.gross_exposure_value,
     * la misma cifra del panel de riesgo). Sin ella el bruto es null: el
     * equity es FIRMADO y derivarlo de él con un corto daba otra cifra
     * que Riesgo (largo 150 + corto −50 + deuda 50: Cartera 200 % del
     * neto frente a 400 % en Riesgo). Nunca una cifra rival.
     */
    grossExposureValue?: number | null;
    cash: number | null | undefined;
    cashAssets?: number | null;
    marginDebt?: number | null;
    totalValue: number | null | undefined;
}): NetRisk | null {
    const equityValue = finite(input.equityValue);
    const netValue = finite(input.totalValue);
    if (equityValue === null || netValue === null) return null;
    const splitDebt = finite(input.marginDebt);
    const cashNet = finite(input.cash);
    const marginDebt = splitDebt !== null
        ? Math.max(splitDebt, 0)
        : cashNet !== null
            ? Math.max(-cashNet, 0)
            : 0;
    const netPositive = netValue > 0;
    const ratio = (value: number): number | null => (netPositive ? value / netValue : null);
    const grossExposure = finite(input.grossExposureValue);
    return {
        netValue,
        equityValue,
        marginDebt,
        leveraged: marginDebt > 0,
        grossExposurePctNet: grossExposure !== null && grossExposure >= 0
            ? ratio(grossExposure)
            : null,
        debtPctNet: ratio(marginDebt),
        scenarios: NET_RISK_SHOCKS.map((shockPct) => {
            const deltaValue = equityValue * shockPct;
            return {
                shockPct,
                deltaValue,
                netAfter: netValue + deltaValue,
                netChangePct: ratio(deltaValue),
            };
        }),
        wipeoutShockPct: netPositive && equityValue > 0 ? -netValue / equityValue : null,
    };
}

/** Peso de una posición sobre el patrimonio neto (ratio); null sin neto positivo. */
export function weightOnNet(
    value: number | null | undefined,
    netValue: number | null | undefined,
): number | null {
    const v = finite(value);
    const net = finite(netValue);
    if (v === null || net === null || net <= 0) return null;
    return v / net;
}
