/**
 * Objetivos FIRE y rebalanceo a pesos objetivo (idea portada de
 * Wealthfolio), en espejo del motor puro del data-engine
 * (`curva_paper_fire.py`: número FIRE, progreso, años y bandas).
 *
 * Todo es cálculo sobre supuestos que introduce la persona —gasto anual,
 * tasa de retirada y rentabilidad supuesta— para investigar escenarios.
 * No es asesoramiento financiero y no emite órdenes: el rebalanceo solo
 * muestra el importe que acercaría cada peso a su objetivo.
 */

export interface FireInput {
    /** Patrimonio actual en divisa base (dato real de la cartera). */
    patrimonio: number;
    /** Gasto anual que se quiere cubrir, supuesto editable. */
    gastoAnual: number;
    /** Tasa de retirada supuesta en % (4 = regla clásica del 4 %). */
    tasaRetiradaPct: number;
    /** Aportación mensual supuesta. */
    aportacionMensual: number;
    /** Rentabilidad anual supuesta en %, antes de inflación e impuestos. */
    rentabilidadAnualPct: number;
    /** Horizonte en años para la cuota necesaria y la proyección. */
    horizonteAnos: number;
}

export interface FireScenario {
    rentabilidadAnualPct: number;
    patrimonioProyectado: number;
    anosHastaObjetivo: number | null;
}

export interface FireResult {
    objetivo: number;
    progresoPct: number;
    falta: number;
    alcanzado: boolean;
    /** Aportación mensual que llegaría al objetivo en el horizonte. */
    aportacionNecesariaMensual: number;
    anosHastaObjetivo: number | null;
    escenarios: FireScenario[];
}

const MAX_ANOS = 100;

function proyectar(patrimonio: number, mensual: number, rentabilidadAnualPct: number, meses: number): number {
    const mensualRate = Math.pow(1 + rentabilidadAnualPct / 100, 1 / 12) - 1;
    let saldo = patrimonio;
    for (let mes = 0; mes < meses; mes += 1) {
        saldo = saldo * (1 + mensualRate) + mensual;
    }
    return saldo;
}

function anosHasta(patrimonio: number, objetivo: number, mensual: number, rentabilidadAnualPct: number): number | null {
    if (patrimonio >= objetivo) return 0;
    const mensualRate = Math.pow(1 + rentabilidadAnualPct / 100, 1 / 12) - 1;
    let saldo = patrimonio;
    for (let mes = 1; mes <= MAX_ANOS * 12; mes += 1) {
        saldo = saldo * (1 + mensualRate) + mensual;
        if (saldo >= objetivo * (1 - 1e-9)) return Math.ceil(mes / 12);
    }
    return null;
}

/** Resultado FIRE o null si algún supuesto no es válido (no se inventa). */
export function calcularFire(input: FireInput): FireResult | null {
    const { patrimonio, gastoAnual, tasaRetiradaPct, aportacionMensual, rentabilidadAnualPct, horizonteAnos } = input;
    if (![patrimonio, gastoAnual, tasaRetiradaPct, aportacionMensual, rentabilidadAnualPct, horizonteAnos].every(Number.isFinite)) return null;
    if (patrimonio < 0 || gastoAnual <= 0 || tasaRetiradaPct <= 0 || tasaRetiradaPct > 10) return null;
    // El escenario bajo resta 2 pp: con rentabilidad <= -98 % caería a
    // -100 % o menos y Math.pow(negativo, 1/12) daría NaN en pantalla.
    // Horizonte tecleado < 1 mes redondeaba a 0 meses y la cuota salía
    // Infinity; ambos son supuestos inválidos, no cifras.
    if (aportacionMensual < 0 || rentabilidadAnualPct <= -98 || horizonteAnos <= 0 || horizonteAnos > MAX_ANOS) return null;
    if (Math.round(horizonteAnos * 12) < 1) return null;

    const objetivo = gastoAnual / (tasaRetiradaPct / 100);
    const meses = Math.round(horizonteAnos * 12);
    const mensualRate = Math.pow(1 + rentabilidadAnualPct / 100, 1 / 12) - 1;
    const patrimonioSinAportar = patrimonio * Math.pow(1 + mensualRate, meses);
    const factorCuota = mensualRate === 0 ? meses : (Math.pow(1 + mensualRate, meses) - 1) / mensualRate;
    const aportacionNecesariaMensual = Math.max(0, (objetivo - patrimonioSinAportar) / factorCuota);

    const escenarios = [-2, 0, 2].map((delta) => {
        const rentabilidad = rentabilidadAnualPct + delta;
        return {
            rentabilidadAnualPct: rentabilidad,
            patrimonioProyectado: proyectar(patrimonio, aportacionMensual, rentabilidad, meses),
            anosHastaObjetivo: anosHasta(patrimonio, objetivo, aportacionMensual, rentabilidad),
        };
    });

    // Desbordamiento (rentabilidad/patrimonio enormes tecleados): ninguna
    // cifra no finita llega a la tarjeta como si fuera un resultado.
    if (!Number.isFinite(objetivo) || !Number.isFinite(aportacionNecesariaMensual)
        || escenarios.some((e) => !Number.isFinite(e.patrimonioProyectado))) return null;
    return {
        objetivo,
        progresoPct: (patrimonio / objetivo) * 100,
        falta: Math.max(objetivo - patrimonio, 0),
        alcanzado: patrimonio >= objetivo,
        aportacionNecesariaMensual,
        anosHastaObjetivo: escenarios[1].anosHastaObjetivo,
        escenarios,
    };
}

export interface RebalanceRow {
    label: string;
    currentPct: number;
    targetPct: number;
    bandPct: number;
    withinBand: boolean;
    /** Importe que llevaría el peso al objetivo: positivo comprar, negativo vender. */
    ajuste: number;
}

/**
 * Filas de rebalanceo desde las desviaciones reales del plan
 * (`deviations` del data-engine) y el valor total de la cartera.
 * Devuelve [] si el total no es positivo o no hay objetivos.
 */
export function filasRebalanceo(
    deviations: readonly { label?: unknown; current_pct?: unknown; target_pct?: unknown; band_pct?: unknown }[],
    portfolioValue: number,
): RebalanceRow[] {
    if (!Number.isFinite(portfolioValue) || portfolioValue <= 0) return [];
    const rows: RebalanceRow[] = [];
    for (const deviation of deviations) {
        const label = typeof deviation.label === 'string' ? deviation.label.trim() : '';
        // Number(null) y Number('') son 0: un peso desconocido se pintaría
        // como 0 % y el ajuste sugeriría comprar el objetivo entero.
        const pct = (value: unknown): number =>
            typeof value === 'number' || (typeof value === 'string' && value.trim())
                ? Number(value)
                : Number.NaN;
        const currentPct = pct(deviation.current_pct);
        const targetPct = pct(deviation.target_pct);
        const bandPct = pct(deviation.band_pct);
        if (!label || ![currentPct, targetPct, bandPct].every(Number.isFinite)) continue;
        rows.push({
            label,
            currentPct,
            targetPct,
            bandPct,
            withinBand: Math.abs(currentPct - targetPct) <= bandPct,
            ajuste: ((targetPct - currentPct) / 100) * portfolioValue,
        });
    }
    return rows.sort((a, b) => Math.abs(b.ajuste) - Math.abs(a.ajuste));
}
