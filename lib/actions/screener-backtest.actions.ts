'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';

/* Backtest PIT del screener (POST /api/screeners/backtest).
   El backend solo usa fundamentales publicados (filed) antes de cada
   decisión, ejecuta en la sesión siguiente y descuenta costes por lado;
   los sesgos no eliminables viajan en `avisos` y se pintan tal cual. */

export type ScreenerBacktestMetrics = {
    retorno_total: number;
    cagr: number | null;
    volatilidad_anual: number | null;
    sharpe: number | null;
    max_drawdown: number;
    valor_final: number;
};

export type ScreenerBacktestResult = {
    estado: 'ok' | 'insuficiente';
    motivo?: string;
    inicio: string | null;
    fin: string | null;
    supuestos: {
        comision_bps: number;
        slippage_bps: number;
        coste_por_lado_bps: number;
        rebalanceo: string;
        top_n: number;
        benchmark: string;
        base_precio: string;
        ejecucion: string;
    };
    avisos: string[];
    neto: ScreenerBacktestMetrics | null;
    bruto: ScreenerBacktestMetrics | null;
    benchmark: ScreenerBacktestMetrics | null;
    exceso_cagr: number | null;
    costes_totales: number | null;
    rotacion_anual: number | null;
    periodos_ganados: number;
    periodos_comparados: number;
    rebalanceos: Array<{
        decision: string;
        ejecucion: string;
        candidatas: number;
        cumplen: number;
        excluidas: { sin_dato: number; caduco: number; sin_precio: number; no_cumple: number };
        seleccionadas: Array<{ ticker: string; ranking: number; conocido_desde: string }>;
        max_conocido_desde: string | null;
        rotacion?: number;
        coste?: number;
    }>;
    series_no_verificables?: Partial<Record<"strategy" | "benchmark", "mixed_price_basis">>;
    curva: Array<{ fecha: string; neto: number | null; bruto: number | null; benchmark: number | null }>;
    cobertura?: {
        metricas: string[];
        empresas_con_dato_fechado: number;
        observaciones_fechadas: number;
        filas_excluidas_sin_fecha_publicacion: number;
        empresas_con_precios: number;
        sesiones_benchmark: number;
        desde: string;
    };
};

export type ScreenerBacktestInput = {
    metric: string;
    operator: '>=' | '<=' | '>' | '<';
    threshold: number;
    rankingDirection: 'asc' | 'desc';
    topN: number;
    rebalance: 'monthly' | 'quarterly';
    commissionBps: number;
    slippageBps: number;
    years: number;
};

export async function runScreenerBacktest(input: ScreenerBacktestInput): Promise<ScreenerBacktestResult> {
    await requireAuthenticatedUser();
    return researchRequest<ScreenerBacktestResult>('/api/screeners/backtest', {
        method: 'POST',
        body: jsonBody({
            criteria: [{ metric: input.metric, operator: input.operator, threshold: input.threshold }],
            ranking_metric: input.metric,
            ranking_direction: input.rankingDirection,
            top_n: input.topN,
            rebalance: input.rebalance,
            commission_bps: input.commissionBps,
            slippage_bps: input.slippageBps,
            years: input.years,
        }),
        // app/(root)/layout.tsx allows 60 s; leave time for auth and the response.
        timeoutMs: 50_000,
        retryOnTimeout: false,
    });
}
