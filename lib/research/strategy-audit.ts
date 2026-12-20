/**
 * Vista de las estrategias auditadas del Strategy Lab (puro, sin i18n).
 *
 * Lee la respuesta de GET /strategy-lab/verdicts con validación estricta: una cifra ausente, no finita o de
 * tipo inesperado queda en `null` (se muestra N/D); nunca se rellena con 0. Los fallos de las comprobaciones
 * se ordenan primero y no se esconden. Nada aquí es una recomendación.
 */
export type CheckState = 'pasa' | 'falla' | 'nd';

/** Veredictos del motor (slugs) -> clave i18n; nunca se pinta el slug crudo. */
export const STRATEGY_VERDICT_KEYS = {
    sin_senal_de_overfitting_detectada: 'propicks.audit.verdictValue.sinSenal',
    dudoso: 'propicks.audit.verdictValue.dudoso',
    probablemente_ajustado_al_pasado: 'propicks.audit.verdictValue.ajustadoAlPasado',
    no_calculable: 'propicks.audit.verdictValue.noCalculable',
    referencia: 'propicks.audit.verdictValue.referencia',
} as const;

export function strategyVerdictKey(verdict: string): (typeof STRATEGY_VERDICT_KEYS)[keyof typeof STRATEGY_VERDICT_KEYS] {
    return STRATEGY_VERDICT_KEYS[verdict as keyof typeof STRATEGY_VERDICT_KEYS]
        ?? 'propicks.audit.verdictValue.noCalculable';
}

export type AuditCheck = {
    id: string;
    name: string;
    state: CheckState;
    value: number | string | boolean | string[] | null;
    threshold: number | null;
    reason: string;
};

export type RegimeStat = { n: number | null; sharpe: number | null; annualReturn: number | null; enough: boolean };

export type StrategyAudit = {
    key: string;
    runKey: string;
    verdict: string;
    state: string;
    asOf: string | null;
    dsr: number | null;
    variants: number | null;
    obs: number | null;
    metrics: { sharpe: number | null; annualReturn: number | null; vol: number | null; maxDrawdown: number | null; n: number | null; positiveMonths: number | null; worstMonth: number | null };
    benchmarkBeaten: boolean | null;
    sharpeDeltaBenchmark: number | null;
    /** Rotación anual (veces el capital al año); null si no se declaró. */
    annualTurnover: number | null;
    /** Estabilidad por tramos contiguos de la exploración (descriptiva,
     *  no es fuera de muestra): fracción de tramos con Sharpe positivo y
     *  peor tramo. Null en veredictos anteriores a medirla. */
    segmentStability: { positiveFraction: number | null; worstSharpe: number | null; segments: number } | null;
    costBp: number | null;
    breakEvenCostBp: number | null;
    pbo: number | null;
    prereg: { registered: boolean; sha: string | null; registeredAt: string | null; dataUntil: string | null; newData: boolean | null; rulesChanged: boolean | null } | null;
    drawdown: { max: number | null; maxDuration: number | null; currentDuration: number | null; recovered: boolean | null } | null;
    market: { name: string; sharpe: number | null; maxDrawdown: number | null; delta: number | null; beaten: boolean | null } | null;
    delay: { state: string; baseSharpe: number | null; delaySharpe: number | null; note: string | null } | null;
    regimes: { trend: Record<string, RegimeStat>; volatility: Record<string, RegimeStat>; unlabeled: number | null; minSessions: number | null; definition: string | null } | null;
    checks: AuditCheck[];
    counts: { total: number | null; pass: number | null; fail: number | null; nd: number | null } | null;
    warnings: string[];
};

function rec(value: unknown): Record<string, unknown> | null {
    return value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

export function finiteOrNull(value: unknown): number | null {
    if (typeof value === 'number') return Number.isFinite(value) ? value : null;
    // Solo texto decimal: Number('  '), Number([]) y Number('0x10') daban
    // 0/16, y una métrica ausente se pintaba como cifra real.
    if (typeof value !== 'string' || !/^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/.test(value.trim())) return null;
    const parsed = Number(value.trim());
    return Number.isFinite(parsed) ? parsed : null;
}

function boolOrNull(value: unknown): boolean | null {
    return typeof value === 'boolean' ? value : null;
}

function strOrNull(value: unknown): string | null {
    return typeof value === 'string' && value.trim() !== '' ? value : null;
}

function regimeGroup(group: unknown): Record<string, RegimeStat> {
    const out: Record<string, RegimeStat> = {};
    const g = rec(group);
    if (!g) return out;
    for (const [name, raw] of Object.entries(g)) {
        const r = rec(raw);
        if (!r) continue;
        const enough = r.estado === 'ok';
        out[name] = {
            n: finiteOrNull(r.n),
            // Sin muestra suficiente no hay cifra, aunque el campo venga: N/D, nunca 0.
            sharpe: enough ? finiteOrNull(r.sharpe) : null,
            annualReturn: enough ? finiteOrNull(r.retorno_anual_aritmetico) : null,
            enough,
        };
    }
    return out;
}

const CHECK_STATES: ReadonlySet<string> = new Set(['pasa', 'falla', 'nd']);
const STATE_ORDER: Record<CheckState, number> = { falla: 0, nd: 1, pasa: 2 };

function parseChecks(raw: unknown): AuditCheck[] {
    const items = Array.isArray(raw) ? raw : [];
    const out: AuditCheck[] = [];
    for (const item of items) {
        const r = rec(item);
        if (!r || typeof r.id !== 'string' || typeof r.estado !== 'string' || !CHECK_STATES.has(r.estado)) continue;
        const v = r.valor;
        const value =
            typeof v === 'number' ? finiteOrNull(v)
            : typeof v === 'string' || typeof v === 'boolean' ? v
            : Array.isArray(v) && v.every((x) => typeof x === 'string') ? (v as string[])
            : null;
        out.push({
            id: r.id,
            name: typeof r.nombre === 'string' ? r.nombre : r.id,
            state: r.estado as CheckState,
            value,
            threshold: finiteOrNull(r.umbral),
            reason: typeof r.motivo === 'string' ? r.motivo : '',
        });
    }
    // Estable: los fallos primero, luego N/D, luego lo que pasa; dentro de cada grupo, el orden del motor.
    return out.map((c, i) => ({ c, i })).sort((a, b) => STATE_ORDER[a.c.state] - STATE_ORDER[b.c.state] || a.i - b.i).map(({ c }) => c);
}

export function parseStrategyAudit(row: unknown): StrategyAudit | null {
    const r = rec(row);
    if (!r || typeof r.estrategia !== 'string' || r.estrategia.trim() === '' || typeof r.run_key !== 'string' || r.run_key.trim() === '') return null;
    const lote = rec(r.lote) ?? {};
    const m = rec(lote.metricas) ?? {};
    const aud = rec(lote.auditoria);
    const pre = rec(lote.prereg);
    const dd = rec(aud?.drawdown);
    const vm = rec(aud?.vs_mercado);
    const mk = rec(vm?.mercado);
    const rt = rec(aud?.retraso);
    const rg = rec(aud?.regimenes);
    const ck = rec(lote.comprobaciones);
    const est = rec(lote.estabilidad_tramos);
    const counts = ck
        ? {
              total: finiteOrNull(ck.n_comprobaciones),
              pass: finiteOrNull(ck.n_pasa),
              fail: finiteOrNull(ck.n_falla),
              nd: finiteOrNull(ck.n_nd),
          }
        : null;
    const checks = parseChecks(ck?.items);
    const failCount = counts?.fail ?? checks.filter((c) => c.state === 'falla').length;
    // Defensa sobre veredictos ya guardados: el verde solo-DSR con
    // comprobaciones en Falla se degrada a dudoso tambien al leer, y el
    // benchmark (referencia, no candidata) no lleva veredicto propio.
    const isBenchmark = lote.es_benchmark === true || r.estrategia.startsWith('benchmark_');
    const rawVerdict = strOrNull(r.veredicto) ?? 'no_calculable';
    const verdict = isBenchmark
        ? 'referencia'
        : rawVerdict === 'sin_senal_de_overfitting_detectada' && failCount > 0
            ? 'dudoso'
            : rawVerdict;
    const rawDsr = finiteOrNull(r.dsr);
    return {
        key: r.estrategia,
        runKey: r.run_key,
        verdict,
        state: strOrNull(r.estado) ?? 'no_declarado',
        asOf: strOrNull(r.as_of),
        // DSR es una probabilidad estimada: 0/1 exactos son saturacion
        // de la CDF, no certeza. Se acota a la precision mostrada.
        dsr: isBenchmark || rawDsr === null ? null : Math.min(0.9999, Math.max(0.0001, rawDsr)),
        variants: finiteOrNull(lote.contador_total) ?? finiteOrNull(r.n_trials),
        obs: finiteOrNull(r.n_obs),
        metrics: {
            sharpe: finiteOrNull(m.sharpe),
            annualReturn: finiteOrNull(m.retorno_anual_aritmetico),
            vol: finiteOrNull(m.vol_anual),
            maxDrawdown: finiteOrNull(m.dd_max),
            n: finiteOrNull(m.n),
            positiveMonths: finiteOrNull(m.meses_positivos_pct),
            worstMonth: finiteOrNull(m.peor_mes),
        },
        benchmarkBeaten: boolOrNull(lote.bate_benchmark),
        sharpeDeltaBenchmark: finiteOrNull(lote.delta_sharpe_vs_benchmark),
        annualTurnover: finiteOrNull(lote.rotacion_anual),
        segmentStability: est
            ? {
                  positiveFraction: finiteOrNull(est.fraccion_positiva),
                  worstSharpe: finiteOrNull(est.peor_sharpe),
                  segments: Array.isArray(est.segmentos) ? est.segmentos.length : 0,
              }
            : null,
        costBp: finiteOrNull(lote.coste_lado_bp),
        breakEvenCostBp: finiteOrNull(lote.coste_equilibrio_bp_lado),
        pbo: finiteOrNull(rec(lote.pbo)?.pbo),
        prereg: pre
            ? {
                  registered: pre.estado === 'preregistrada',
                  sha: strOrNull(pre.sha),
                  registeredAt: strOrNull(pre.registrada_en),
                  dataUntil: strOrNull(pre.datos_hasta),
                  newData: boolOrNull(pre.datos_nuevos),
                  rulesChanged: boolOrNull(pre.reglas_modificadas),
              }
            : null,
        drawdown: dd
            ? {
                  max: finiteOrNull(dd.dd_max),
                  maxDuration: finiteOrNull(dd.dur_max_sesiones),
                  currentDuration: finiteOrNull(dd.dur_actual_sesiones),
                  recovered: boolOrNull(dd.recuperado),
              }
            : null,
        market: mk
            ? {
                  name: strOrNull(mk.nombre) ?? 'SPY',
                  sharpe: finiteOrNull(mk.sharpe),
                  maxDrawdown: finiteOrNull(mk.dd_max),
                  delta: finiteOrNull(vm?.delta_sharpe),
                  beaten: boolOrNull(vm?.bate_mercado),
              }
            : null,
        delay: rt
            ? {
                  state: strOrNull(rt.estado) ?? 'no_declarado',
                  baseSharpe: finiteOrNull(rt.sharpe_base),
                  delaySharpe: finiteOrNull(rt.sharpe_retraso),
                  note: strOrNull(rt.nota),
              }
            : null,
        regimes: rg
            ? {
                  trend: regimeGroup(rg.tendencia),
                  volatility: regimeGroup(rg.volatilidad),
                  unlabeled: finiteOrNull(rg.n_sin_etiqueta),
                  minSessions: finiteOrNull(rg.min_sesiones),
                  definition: strOrNull(rg.definicion),
              }
            : null,
        checks,
        counts,
        warnings: Array.isArray(r.avisos) ? r.avisos.filter((x): x is string => typeof x === 'string') : [],
    };
}

export function parseStrategyAudits(payload: unknown): StrategyAudit[] {
    const list = rec(payload)?.verdicts;
    if (!Array.isArray(list)) return [];
    return list.map(parseStrategyAudit).filter((x): x is StrategyAudit => x !== null);
}

/** Capability from the same API that enforces the audit write gate. */
export function parseStrategyRunAvailability(payload: unknown): boolean | null {
    return boolOrNull(rec(payload)?.puede_ejecutar);
}

/** Estado del panel de datos, con o sin veredictos: distingue «faltan
 * series» de «datos listos, auditoría sin correr» y declara la frescura
 * (última sesión común, series rezagadas y si los ETF se actualizan
 * solos). Null si el payload no lo trae o no es fiable. */
export type StrategyPanel = {
    ready: boolean;
    missing: string[];
    commonSessions: number | null;
    from: string | null;
    to: string | null;
    /** ETF cuya última sesión queda >7 días tras la serie más fresca. */
    lagging: string[];
    /** 'programada' con clave Tiingo del tenant; 'sin_clave_tiingo' si
     * nadie actualiza los ETF; null si el servidor no lo declara. */
    etfUpdate: 'programada' | 'sin_clave_tiingo' | null;
};

export function parseStrategyPanel(payload: unknown): StrategyPanel | null {
    const panel = rec(rec(payload)?.panel);
    if (!panel) return null;
    const missing = Array.isArray(panel.faltan)
        ? panel.faltan.filter((x): x is string => typeof x === 'string' && x.trim() !== '')
        : [];
    const sessions = finiteOrNull(panel.sesiones_comunes);
    if (panel.estado !== 'listo' && panel.estado !== 'datos_pendientes') return null;
    return {
        ready: panel.estado === 'listo' && missing.length === 0,
        missing,
        commonSessions: sessions !== null && sessions >= 0 ? Math.trunc(sessions) : null,
        from: strOrNull(panel.desde),
        to: strOrNull(panel.hasta),
        lagging: Array.isArray(panel.rezagadas)
            ? panel.rezagadas.filter((x): x is string => typeof x === 'string' && x.trim() !== '')
            : [],
        etfUpdate: panel.actualizacion_etf === 'programada' || panel.actualizacion_etf === 'sin_clave_tiingo'
            ? panel.actualizacion_etf
            : null,
    };
}
