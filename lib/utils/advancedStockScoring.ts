/**
 * Sistema Avanzado de Scoring de Acciones - Similar a Investing Pro
 *
 * Incluye:
 * - Comparación con sector (crucial según Investing Pro)
 * - Múltiples categorías: Valor, Crecimiento, Rentabilidad, Flujo de Caja, Impulso, Deuda/Liquidez
 * - Scoring similar a Piotroski F-Score pero más completo
 *
 * Motor multifactorial que pondera métricas comparándolas siempre contra pares del sector.
 *
 * FÓRMULA DE SCORING (pesos calibrados, suman 1.0):
 *   overallScore = round( Σ categoría·peso / Σ pesos con datos )
 *   value 0.15 + growth 0.20 + profitability 0.25 + cashFlow 0.15 +
 *   momentum 0.10 + debtLiquidity 0.15 (con cobertura completa el divisor es 1)
 * Cada categoría puntúa 0-100. Rentabilidad pesa más (25%) porque discrimina
 * calidad del negocio; momentum pesa menos (10%) porque es el factor más ruidoso.
 * Ver SCORING_WEIGHTS: es la única fuente de verdad de los pesos.
 *
 * CRITERIO ÚNICO de datos ausentes (mismo que ProPicks/embudo): una categoría
 * sin ningún dato de entrada NO vale 0 ni 50 neutro en el score general; se
 * excluye y los pesos se renormalizan sobre las categorías con datos,
 * declarando la cobertura en `scoreCoverage`/`facts`. Por debajo del mínimo
 * de cobertura (60 % del peso) el score se declara insuficiente: no es
 * comparable con uno de cobertura completa. Dentro de una categoría con
 * datos, los puntos son evidencia acumulada por submétrica presente.
 */

import { getSectorAverages } from '@/lib/actions/sectorData.actions';
import { getGrade } from '@/lib/utils/grade-scale';
import { filterCandlesUpTo } from '@/lib/utils/candleCutoff';
import { computeComparableCategoryScores } from '@/lib/utils/sectorMetrics';
import { formatNumber, formatPercent } from '@/lib/format';
import {
    dailyChangePoints,
    ebitdaGrowthPoints,
    epsGrowthPoints,
    netMarginPoints,
    percentToRatio,
    revenueGrowthPoints,
    roaPoints,
    roePoints,
} from '@/lib/utils/profitabilityPoints';

/**
 * Pesos calibrados del scoring general. ÚNICA fuente de verdad:
 * el cálculo de `overallScore` y la UI (desglose por categoría) deben usar
 * esta constante, nunca literales duplicados.
 * Suma total = 1.0 (validado por el test propicks-guard).
 */
export const SCORING_WEIGHTS = {
    value: 0.15,
    growth: 0.20,
    profitability: 0.25,
    cashFlow: 0.15,
    momentum: 0.10,
    debtLiquidity: 0.15,
} as const;

export interface AdvancedScoreData {
    overallScore: number; // 0-100
    grade: 'A+' | 'A' | 'A-' | 'B+' | 'B' | 'B-' | 'C+' | 'C' | 'C-' | 'D' | 'F';
    categoryScores: {
        value: number;          // Valor relativo (P/E, P/B, P/S, EV/EBITDA)
        growth: number;         // Crecimiento (ingresos, EPS, FCF)
        profitability: number; // Rentabilidad (márgenes, ROE, ROA)
        cashFlow: number;       // Flujo de caja (FCF, OCF, ratios)
        momentum: number;       // Impulso (retornos 3/6/12M, RSI, proximity to 52W high)
        debtLiquidity: number; // Deuda y liquidez (D/E, Current Ratio, Interest Coverage)
    };
    sectorComparison: {
        sector: string;
        sectorAverage: {
            value: number | null;
            growth: number | null;
            profitability: number | null;
            cashFlow: number | null;
            momentum: number | null;
            debtLiquidity: number | null;
        };
        vsSector: {
            value: number | null;      // + si está mejor, - si está peor
            growth: number | null;
            profitability: number | null;
            cashFlow: number | null;
            momentum: number | null;
            debtLiquidity: number | null;
        };
    } | null;
    reasons: {
        strengths: string[];
        weaknesses: string[];
        opportunities: string[];
        threats: string[];
    };
    /** Instante de corte de los datos usados (ISO). Ningún dato posterior a asOf entra al cálculo. */
    asOf: string;
    /**
     * Cobertura del score general: fracción del peso con datos, categorías
     * presentes/ausentes y si alcanza el mínimo comparable (60 %). Las
     * ausentes quedaron fuera del cálculo (renormalización), no entraron
     * como 0 ni como 50 neutro.
     */
    scoreCoverage?: {
        coveredWeight: number;
        sufficient: boolean;
        presentCategories: string[];
        missingCategories: string[];
    };
    /**
     * Foto de las métricas reales que alimentaron el score (precio, PER, márgenes...).
     * Todo número mostrado en UI o en `reasons` debe existir aquí: es la base
     * de la validación anti-alucinación (ver lib/utils/propicksValidation.ts).
     */
    facts: Record<string, number | string>;
}

// Esta función ahora usa getSectorAverages de sectorData.actions que obtiene datos reales

/**
 * Calcula score avanzado de una acción comparándola con su sector.
 * @param financialData métricas/quote/perfil (solo datos con timestamp <= asOf).
 * @param historicalData velas hasta `asOf`; la última vela fija el corte si no se pasa `asOf`.
 * @param asOf corte explícito (ISO). Por defecto: última vela o `now`. Nunca usa datos futuros.
 */
/**
 * Entrada del scoring: métricas del proveedor, perfil, quote y comparación
 * con índice. Frontera externa sin esquema: todo `unknown` y se estrecha
 * campo a campo con `asRecord`/`getNumeric`.
 */
export interface ScoringFinancialData {
    metrics?: unknown;
    profile?: unknown;
    quote?: unknown;
    indexComparison?: unknown;
}

const asRecord = (value: unknown): Record<string, unknown> =>
    value !== null && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : {};

export async function calculateAdvancedStockScore(
    financialData: ScoringFinancialData,
    historicalData?: { prices: number[]; dates: number[] },
    asOf?: string
): Promise<AdvancedScoreData> {
    const metricsContainer = asRecord(financialData.metrics);
    const nestedMetrics = metricsContainer.metric;
    const metrics = (
        nestedMetrics !== null && typeof nestedMetrics === 'object'
            ? nestedMetrics
            : metricsContainer
    ) as Record<string, unknown>;
    const profile = asRecord(financialData.profile);
    const quote = asRecord(financialData.quote);
    const indexComparison = asRecord(financialData.indexComparison);

    const sectorRaw = profile.finnhubIndustry ?? profile.industry;
    const sector = typeof sectorRaw === 'string' && sectorRaw.length > 0 ? sectorRaw : 'Desconocido';

    // Obtener promedios reales del sector desde la API
    // IMPORTANTE: Si no hay datos disponibles, no inventamos valores
    const sectorData = await getSectorAverages(sector);

    if (!sectorData) {
        // Sin datos del sector, usar valores neutrales pero indicarlo
        console.warn(`No hay datos disponibles del sector ${sector} para comparación`);
    }

    // Sin datos del sector no hay media que inventar: null (la comparación
    // sale null más abajo), nunca un 50 neutro disfrazado de promedio.
    const sectorAverages = sectorData?.averages || {
        value: null,
        growth: null,
        profitability: null,
        cashFlow: null,
        momentum: null,
        debtLiquidity: null,
    };

    // Usar métricas promedio del sector para comparaciones más precisas
    // Solo usar si están disponibles
    const sectorMetrics = sectorData?.metrics;

    const categoryScores = {
        value: 0,
        growth: 0,
        profitability: 0,
        cashFlow: 0,
        momentum: 0,
        debtLiquidity: 0,
    };

    const strengths: string[] = [];
    const weaknesses: string[] = [];
    const opportunities: string[] = [];
    const threats: string[] = [];

    // Corte temporal: última vela disponible o instante actual. Garantiza no usar datos futuros.
    const lastCandleTs = historicalData && historicalData.dates.length > 0
        ? historicalData.dates[historicalData.dates.length - 1]
        : null;
    const resolvedAsOf = asOf
        ?? (lastCandleTs !== null ? new Date(lastCandleTs * 1000).toISOString() : new Date().toISOString());

    // V3: el corte temporal FILTRA, no etiqueta. Ninguna vela posterior a
    // resolvedAsOf entra en momentum ni en `facts` (antes `asOf` se
    // devolvía como etiqueta mientras el cálculo consumía todas las velas).
    const candles = historicalData ? filterCandlesUpTo(historicalData, resolvedAsOf) : undefined;
    const explicitCutoff = asOf !== undefined;
    const asOfTsSec = Date.parse(resolvedAsOf) / 1000;

    // Foto de métricas reales para trazabilidad (solo se rellena con valores no nulos).
    const facts: Record<string, number | string> = { sector };

    // Helper para obtener valores numéricos
    const getNumeric = (value: unknown): number | null => {
        if (value === null || value === undefined || value === '') return null;
        const num = typeof value === 'string' ? parseFloat(value.replace(/,/g, '')) : Number(value);
        return isNaN(num) ? null : num;
    };

    const getMetric = (...names: string[]): number | null => {
        for (const name of names) {
            const value = getNumeric(metrics[name]);
            if (value !== null) return value;
        }
        return null;
    };

    // ========== 1. VALUE (Valor Relativo) ==========
    const pe = getMetric('peTTM', 'pe', 'priceToEarnings', 'peRatio');
    const pb = getMetric('pbTTM', 'pb', 'pbQuarterly', 'pbAnnual', 'priceToBook');
    const ps = getMetric('psTTM', 'ps', 'priceToSales');
    const evEbitda = getMetric('evEbitdaTTM', 'evEbitda', 'enterpriseValueToEbitda');

    // Comparar con sector (P/E bajo es mejor, pero depende del sector)
    if (pe !== null && pe > 0) {
        // V4: sin media real del sector el benchmark por defecto (25) es un
        // criterio GENERICO absoluto, nunca «vs sector»: los textos con la
        // comparacion solo salen con sectorMetrics reales.
        // Una media real 0 o negativa no es comparable economicamente:
        // se trata como ausente (mismo criterio que null).
        const realSectorPE = sectorMetrics?.avgPE != null && sectorMetrics.avgPE > 0 ? sectorMetrics.avgPE : null;
        const sectorPE = realSectorPE ?? 25; // benchmark generico, NO sectorial
        const peScore = pe < sectorPE * 0.8 ? 30 : pe < sectorPE ? 25 : pe < sectorPE * 1.2 ? 20 : 15;
        categoryScores.value += peScore;

        if (realSectorPE !== null) {
            if (pe < realSectorPE * 0.7) {
                strengths.push(`PER bajo vs sector (${formatNumber(pe, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} vs ${formatNumber(realSectorPE, { minimumFractionDigits: 1, maximumFractionDigits: 1 })})`);
            } else if (pe > realSectorPE * 1.5) {
                weaknesses.push(`PER alto vs sector (${formatNumber(pe, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} vs ${formatNumber(realSectorPE, { minimumFractionDigits: 1, maximumFractionDigits: 1 })})`);
            }
        } else if (pe < sectorPE * 0.7) {
            strengths.push(`PER bajo (${formatNumber(pe, { minimumFractionDigits: 1, maximumFractionDigits: 1 })})`);
        } else if (pe > sectorPE * 1.5) {
            weaknesses.push(`PER alto (${formatNumber(pe, { minimumFractionDigits: 1, maximumFractionDigits: 1 })})`);
        }
    }

    // PB comparado con sector
    if (pb !== null && pb > 0) {
        if (sectorMetrics?.avgPB) {
            const sectorPB = sectorMetrics.avgPB;
            const pbScore = pb < sectorPB * 0.8 ? 25 : pb < sectorPB ? 20 : pb < sectorPB * 1.2 ? 15 : 10;
            categoryScores.value += pbScore;

            if (pb < sectorPB * 0.7) {
                strengths.push(`P/B bajo vs sector (${formatNumber(pb, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} vs ${formatNumber(sectorPB, { minimumFractionDigits: 1, maximumFractionDigits: 1 })})`);
            }
        } else {
            const pbScore = pb < 2 ? 25 : pb < 4 ? 20 : pb < 6 ? 15 : 10;
            categoryScores.value += pbScore;
        }
    }
    if (ps !== null && ps > 0) {
        const psScore = ps < 3 ? 20 : ps < 6 ? 15 : ps < 10 ? 10 : 5;
        categoryScores.value += psScore;
    }
    if (evEbitda !== null && evEbitda > 0) {
        const evScore = evEbitda < 12 ? 25 : evEbitda < 18 ? 20 : evEbitda < 25 ? 15 : 10;
        categoryScores.value += evScore;
    }

    // Normalizar a 0-100
    categoryScores.value = Math.min(100, categoryScores.value);

    // ========== 2. GROWTH (Crecimiento) ==========
    const revenueGrowth = getMetric('revenueGrowthTTMYoy', 'revenueGrowth3Y', 'revenueGrowthTTM', 'revenueGrowth');
    const epsGrowth = getMetric('epsGrowthTTMYoy', 'epsGrowth3Y', 'epsGrowthTTM', 'epsGrowth');
    const ebitdaGrowth = getMetric('ebitdaCagr5Y', 'ebitdaGrowthTTM');

    if (revenueGrowth !== null) {
        // Finnhub da el crecimiento en % (150 = +150 %): se divide UNA sola vez.
        const growth = percentToRatio(revenueGrowth);

        // Comparar con sector (crecimiento típico del sector)
        const sectorGrowth = (sectorMetrics?.avgRevenueGrowth ?? null);
        categoryScores.growth += revenueGrowthPoints(revenueGrowth, sectorGrowth);

        // V6: el multiplicador solo aplica con benchmark positivo; con sector
        // en contraccion se compara directo (-5 % si supera a -10 %).
        if (sectorGrowth !== null && growth > (sectorGrowth > 0 ? sectorGrowth * 1.3 : sectorGrowth)) {
            strengths.push(`Crecimiento superior al sector (${formatPercent(growth, { digits: 1 })} vs ${formatPercent(sectorGrowth, { digits: 1 })})`);
        }
    }
    if (epsGrowth !== null) {
        categoryScores.growth += epsGrowthPoints(epsGrowth);
    }
    if (ebitdaGrowth !== null) {
        categoryScores.growth += ebitdaGrowthPoints(ebitdaGrowth);
    }

    categoryScores.growth = Math.min(100, categoryScores.growth);

    // ========== 3. PROFITABILITY (Rentabilidad) ==========
    const netMargin = getMetric('netProfitMarginTTM', 'netProfitMargin', 'profitMargin');
    const roe = getMetric('roeTTM', 'roe', 'returnOnEquity');
    const roa = getMetric('roaTTM', 'roa', 'returnOnAssets');

    if (netMargin !== null) {
        // Conserva el signo: un margen negativo es una pérdida, no rentabilidad.
        const margin = percentToRatio(netMargin);
        const sectorMargin = sectorMetrics?.avgNetMargin ?? null; // Margen promedio del sector real
        categoryScores.profitability += netMarginPoints(netMargin, sectorMargin);

        // V6: el multiplicador solo aplica con benchmark positivo.
        if (sectorMargin !== null && margin > (sectorMargin > 0 ? sectorMargin * 1.2 : sectorMargin)) {
            strengths.push(`Margen neto superior al sector (${formatPercent(margin, { digits: 1 })} vs ${formatPercent(sectorMargin, { digits: 1 })})`);
        }
    }
    if (roe !== null) {
        categoryScores.profitability += roePoints(roe);
    }
    if (roa !== null) {
        categoryScores.profitability += roaPoints(roa);
    }

    categoryScores.profitability = Math.min(100, categoryScores.profitability);

    // ========== 4. CASH FLOW (Flujo de Caja) ==========
    // Nota: Finnhub Basic devuelve ratios por acción o precios
    const cashFlowPerShare = getMetric('cashFlowPerShareTTM', 'cashFlowPerShareQuarterly');
    const priceToFcf = getMetric('pfcfShareTTM', 'pfcfShareAnnual'); // Price / FCF per share

    // Calcular FCF Yield = 1 / PriceToFCF
    let fcfYield = priceToFcf ? (1 / priceToFcf) : null;

    // Si tenemos FCF yield directo
    const evFcf = getMetric('currentEv/freeCashFlowTTM');
    if (evFcf && !fcfYield) fcfYield = 1 / evFcf;

    if (fcfYield !== null && fcfYield > 0) {
        categoryScores.cashFlow += fcfYield > 0.05 ? 40 : fcfYield > 0.03 ? 35 : fcfYield > 0 ? 25 : 10;
        if (fcfYield > 0.05) strengths.push(`FCF yield alto (${formatPercent(fcfYield, { digits: 1 })})`);
    } else if (priceToFcf !== null && priceToFcf > 0 && priceToFcf < 15) {
        // Si yield falla pero P/FCF es bueno (positivo: un P/FCF negativo
        // es FCF negativo, no una ganga; V5 le daba 30 puntos de caja).
        categoryScores.cashFlow += 30;
    } else if (priceToFcf !== null && priceToFcf <= 0) {
        weaknesses.push('FCF por acción negativo (P/FCF sin lectura de valor)');
    }

    if (cashFlowPerShare !== null && cashFlowPerShare > 0) {
        categoryScores.cashFlow += 30;
        strengths.push(`Flujo de caja por acción positivo (${formatNumber(cashFlowPerShare, { minimumFractionDigits: 2, maximumFractionDigits: 2 })})`);
    } else if (cashFlowPerShare !== null && cashFlowPerShare < 0) {
        weaknesses.push('Flujo de caja por acción negativo');
    }

    categoryScores.cashFlow = Math.min(100, categoryScores.cashFlow);

    // ========== 5. MOMENTUM (Impulso) ==========
    // Usar datos históricos si están disponibles (ya filtrados por el corte)
    if (candles && candles.prices.length > 0) {
        const prices = candles.prices;
        const currentPrice = prices[prices.length - 1];

        // Retorno a 3 meses (aprox 63 días)
        if (prices.length > 63) {
            const price3M = prices[prices.length - 63];
            const return3M = ((currentPrice - price3M) / price3M) * 100;
            categoryScores.momentum += return3M > 10 ? 20 : return3M > 5 ? 15 : return3M > 0 ? 10 : 5;
        }

        // Retorno a 6 meses (aprox 126 días)
        if (prices.length > 126) {
            const price6M = prices[prices.length - 126];
            const return6M = ((currentPrice - price6M) / price6M) * 100;
            categoryScores.momentum += return6M > 20 ? 20 : return6M > 10 ? 15 : return6M > 0 ? 10 : 5;
        }

        // Retorno a 12 meses (aprox 252 días)
        if (prices.length > 252) {
            const price12M = prices[prices.length - 252];
            const return12M = ((currentPrice - price12M) / price12M) * 100;
            categoryScores.momentum += return12M > 30 ? 20 : return12M > 15 ? 15 : return12M > 0 ? 10 : 5;
        }

        // Proximidad a máximo de 52 semanas
        if (prices.length > 252) {
            const last52W = prices.slice(-252);
            const max52W = Math.max(...last52W);
            const proximityTo52W = (currentPrice / max52W) * 100;
            categoryScores.momentum += proximityTo52W > 95 ? 20 : proximityTo52W > 90 ? 15 : proximityTo52W > 80 ? 10 : 5;

            if (proximityTo52W > 95) {
                opportunities.push('Cerca del máximo de 52 semanas');
            }
        }
    }

    // Con corte explícito, la cotización solo entra si su timestamp no es
    // posterior al corte; sin timestamp demostrable no se usa (honestidad PIT).
    const quoteTs = getNumeric((quote as Record<string, unknown>)?.t);
    const quoteAfterCutoff = explicitCutoff
        && (quoteTs === null || !Number.isFinite(asOfTsSec) || quoteTs > asOfTsSec);

    // Usar cambio diario si no hay datos históricos
    if (quote.dp && !quoteAfterCutoff) {
        // quote.dp ya viene en % (Finnhub «Percent change»): umbrales +1 % / +2 %, con signo.
        categoryScores.momentum += dailyChangePoints(Number(quote.dp));
    }

    // Comparación con S&P 500: snapshot externo sin fecha; con corte
    // explícito no se puede demostrar point-in-time y se excluye.
    const vsSP500Data = asRecord(indexComparison.vsSP500);
    if (indexComparison.vsSP500 && !explicitCutoff) {
        const vsSP500 = getNumeric(vsSP500Data.change) ?? 0;
        categoryScores.momentum += vsSP500 > 5 ? 20 : vsSP500 > 0 ? 15 : vsSP500 > -5 ? 10 : 5;

        if (vsSP500 > 5) {
            strengths.push(`Supera al S&P 500 (+${formatPercent(vsSP500, { fromRatio: false, digits: 1 })})`);
        } else if (vsSP500 < -10) {
            weaknesses.push(`Bajo desempeño vs S&P 500 (${formatPercent(vsSP500, { fromRatio: false, digits: 1 })})`);
        }
    }

    categoryScores.momentum = Math.min(100, categoryScores.momentum);

    // ========== 6. DEBT & LIQUIDITY (Deuda y Liquidez) ==========
    const debtToEquity = getMetric('totalDebt/totalEquityQuarterly', 'totalDebt/totalEquityAnnual', 'longTermDebt/equityQuarterly');
    const currentRatio = getMetric('currentRatioQuarterly', 'currentRatioAnnual', 'currentRatioTTM');
    const quickRatio = getMetric('quickRatioQuarterly', 'quickRatioAnnual', 'quickRatioTTM');
    const interestCoverage = getMetric('netInterestCoverageTTM', 'netInterestCoverageAnnual');

    // Comparar D/E con sector (importante: diferentes sectores tienen diferentes niveles normales)
    if (debtToEquity !== null) {
        const dte = Math.abs(debtToEquity);

        // V4: sin media real del sector el benchmark por defecto es un
        // criterio GENERICO (heuristico por nombre de sector conocido o
        // 1.5), nunca «vs sector»: los textos con la comparacion solo
        // salen con sectorMetrics reales.
        // Una media real 0 o negativa no es comparable: se trata como ausente.
        const realSectorDte = sectorMetrics?.avgDebtToEquity != null && sectorMetrics.avgDebtToEquity > 0 ? sectorMetrics.avgDebtToEquity : null;
        const sectorNormalDte = realSectorDte ?? (
            sector === 'Financial Services' ? 8.0 :
                sector === 'Energy' ? 3.0 :
                    sector === 'Technology' ? 0.5 : 1.5
        );

        if (dte < sectorNormalDte * 0.7) {
            categoryScores.debtLiquidity += 35;
            strengths.push(realSectorDte !== null
                ? `Baja deuda vs sector (D/E: ${formatNumber(dte, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} vs ${formatNumber(realSectorDte, { minimumFractionDigits: 1, maximumFractionDigits: 1 })})`
                : `Baja deuda (D/E: ${formatNumber(dte, { minimumFractionDigits: 2, maximumFractionDigits: 2 })})`);
        } else if (dte < sectorNormalDte) {
            categoryScores.debtLiquidity += 30;
        } else if (dte < sectorNormalDte * 1.5) {
            categoryScores.debtLiquidity += 20;
        } else {
            categoryScores.debtLiquidity += 10;
            weaknesses.push(realSectorDte !== null
                ? `Alta deuda vs sector (D/E: ${formatNumber(dte, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} vs ${formatNumber(realSectorDte, { minimumFractionDigits: 1, maximumFractionDigits: 1 })})`
                : `Alta deuda (D/E: ${formatNumber(dte, { minimumFractionDigits: 2, maximumFractionDigits: 2 })})`);
        }
    }

    if (currentRatio !== null) {
        categoryScores.debtLiquidity += currentRatio > 2 ? 25 : currentRatio > 1.5 ? 20 : currentRatio > 1 ? 15 : 10;
        if (currentRatio > 2) strengths.push(`Excelente liquidez (ratio: ${formatNumber(currentRatio, { minimumFractionDigits: 2, maximumFractionDigits: 2 })})`);
        else if (currentRatio < 1) threats.push('Problemas de liquidez');
    }

    if (quickRatio !== null) {
        categoryScores.debtLiquidity += quickRatio > 1.5 ? 20 : quickRatio > 1 ? 15 : quickRatio > 0.5 ? 10 : 5;
    }

    if (interestCoverage !== null && interestCoverage > 0) {
        categoryScores.debtLiquidity += interestCoverage > 5 ? 20 : interestCoverage > 3 ? 15 : interestCoverage > 1 ? 10 : 5;
        if (interestCoverage < 1.5) threats.push('Cobertura de intereses baja');
    }

    categoryScores.debtLiquidity = Math.min(100, categoryScores.debtLiquidity);

    // ========== FOTO DE MÉTRICAS REALES (trazabilidad anti-alucinación) ==========
    // Solo entran valores no nulos leídos de financialData/historicalData con t <= asOf.
    // Todo número que la UI muestre de este pick debe existir en `facts`.
    const snapshot = (key: string, value: number | null | undefined) => {
        if (value !== null && value !== undefined && Number.isFinite(value)) {
            facts[key] = Math.round(value * 100) / 100;
        }
    };
    snapshot('pe', getMetric('peTTM', 'pe', 'priceToEarnings', 'peRatio'));
    snapshot('pb', getMetric('pbTTM', 'pb', 'pbQuarterly', 'pbAnnual', 'priceToBook'));
    snapshot('ps', getMetric('psTTM', 'ps', 'priceToSales'));
    snapshot('evEbitda', getMetric('evEbitdaTTM', 'evEbitda', 'enterpriseValueToEbitda'));
    snapshot('revenueGrowth', getMetric('revenueGrowthTTMYoy', 'revenueGrowth3Y', 'revenueGrowthTTM', 'revenueGrowth'));
    snapshot('epsGrowth', getMetric('epsGrowthTTMYoy', 'epsGrowth3Y', 'epsGrowthTTM', 'epsGrowth'));
    snapshot('netMargin', getMetric('netProfitMarginTTM', 'netProfitMargin', 'profitMargin'));
    snapshot('roe', getMetric('roeTTM', 'roe', 'returnOnEquity'));
    snapshot('roa', getMetric('roaTTM', 'roa', 'returnOnAssets'));
    snapshot('priceToFcf', getMetric('pfcfShareTTM', 'pfcfShareAnnual'));
    snapshot('cashFlowPerShare', getMetric('cashFlowPerShareTTM', 'cashFlowPerShareQuarterly'));
    snapshot('debtToEquity', getMetric('totalDebt/totalEquityQuarterly', 'totalDebt/totalEquityAnnual', 'longTermDebt/equityQuarterly'));
    snapshot('currentRatio', getMetric('currentRatioQuarterly', 'currentRatioAnnual', 'currentRatioTTM'));
    snapshot('quickRatio', getMetric('quickRatioQuarterly', 'quickRatioAnnual', 'quickRatioTTM'));
    snapshot('interestCoverage', getMetric('netInterestCoverageTTM', 'netInterestCoverageAnnual'));
    // Precio en facts: con corte explícito es el de la última vela filtrada;
    // `quote.c` es la cotización actual (futuro para el replay).
    snapshot('price', explicitCutoff
        ? (candles && candles.prices.length > 0 ? candles.prices[candles.prices.length - 1] : null)
        : getNumeric((quote as Record<string, unknown>)?.c ?? (quote as Record<string, unknown>)?.price));
    snapshot('vsSP500', getNumeric(vsSP500Data.change));
    if (candles && candles.prices.length > 0) {
        const priceList = candles.prices;
        const lastPrice = priceList[priceList.length - 1];
        const retBack = (back: number): number | null => {
            if (priceList.length <= back) return null;
            const base = priceList[priceList.length - back];
            return base ? ((lastPrice - base) / base) * 100 : null;
        };
        snapshot('return3M', retBack(63));
        snapshot('return6M', retBack(126));
        snapshot('return12M', retBack(252));
        if (priceList.length > 252) {
            const max52W = Math.max(...priceList.slice(-252));
            if (max52W > 0) snapshot('proximity52W', (lastPrice / max52W) * 100);
        }
    }

    // ========== CALCULAR SCORE FINAL ==========
    // Criterio único de datos ausentes: categoría sin ningún dato de entrada
    // queda fuera y los pesos se renormalizan (antes su 0 arrastraba el
    // score como si fuera una medición pésima, y en ProPicks la misma
    // ausencia valía 50 neutro: tres criterios para el mismo hueco).
    const categoryPresent: Record<keyof typeof SCORING_WEIGHTS, boolean> = {
        value: pe !== null || pb !== null || ps !== null || evEbitda !== null,
        growth: revenueGrowth !== null || epsGrowth !== null || ebitdaGrowth !== null,
        profitability: netMargin !== null || roe !== null || roa !== null,
        cashFlow: fcfYield !== null || priceToFcf !== null || cashFlowPerShare !== null,
        momentum: Boolean(
            (candles && candles.prices.length > 63)
            || (quote.dp && !quoteAfterCutoff)
            || (indexComparison.vsSP500 && !explicitCutoff),
        ),
        debtLiquidity: debtToEquity !== null || currentRatio !== null
            || quickRatio !== null || interestCoverage !== null,
    };
    const categoryKeys = Object.keys(SCORING_WEIGHTS) as Array<keyof typeof SCORING_WEIGHTS>;
    const presentCategories = categoryKeys.filter((key) => categoryPresent[key]);
    const missingCategories = categoryKeys.filter((key) => !categoryPresent[key]);
    const coveredWeight = presentCategories.reduce((sum, key) => sum + SCORING_WEIGHTS[key], 0);
    const scoreCoverage = {
        coveredWeight: Math.round(coveredWeight * 1000) / 1000,
        // Mismo mínimo que ProPicks (MIN_SCORE_COVERAGE_RATIO = 0.6).
        sufficient: coveredWeight >= 0.6,
        presentCategories,
        missingCategories,
    };
    facts['cobertura_score_pct'] = Math.round(coveredWeight * 100);
    facts['categorias_con_datos'] = presentCategories.length;
    if (!scoreCoverage.sufficient) facts['cobertura_score_insuficiente'] = 'si';
    const overallScore = coveredWeight > 0
        ? Math.round(
            presentCategories.reduce(
                (sum, key) => sum + categoryScores[key] * SCORING_WEIGHTS[key], 0,
            ) / coveredWeight,
        )
        : 0;

    // V7: el delta vs sector resta scores de la MISMA formula y el MISMO
    // conjunto de metricas en ambos lados (computeComparableCategoryScores).
    // Antes la empresa puntuaba con mas metricas y otras bandas que el
    // sector: igualando multiplos comparables daba vsSector -15.
    const companyComparable = computeComparableCategoryScores({
        pe,
        pb,
        ps,
        revenueGrowth: revenueGrowth !== null ? percentToRatio(revenueGrowth) : null,
        netMargin: netMargin !== null ? percentToRatio(netMargin) : null,
        roe: roe !== null ? percentToRatio(roe) : null,
        roa: roa !== null ? percentToRatio(roa) : null,
        debtToEquity,
        currentRatio,
    });

    // Comparar con promedios del sector (solo si hay datos reales)
    const vsSector = sectorData ? {
        value: sectorAverages.value === null || companyComparable.value === null ? null : companyComparable.value - sectorAverages.value,
        growth: sectorAverages.growth === null || companyComparable.growth === null ? null : companyComparable.growth - sectorAverages.growth,
        profitability: sectorAverages.profitability === null || companyComparable.profitability === null ? null : companyComparable.profitability - sectorAverages.profitability,
        cashFlow: sectorAverages.cashFlow === null || companyComparable.cashFlow === null ? null : companyComparable.cashFlow - sectorAverages.cashFlow,
        momentum: sectorAverages.momentum === null || companyComparable.momentum === null ? null : companyComparable.momentum - sectorAverages.momentum,
        debtLiquidity: sectorAverages.debtLiquidity === null || companyComparable.debtLiquidity === null ? null : companyComparable.debtLiquidity - sectorAverages.debtLiquidity,
    } : {
        value: null, // Sin comparación disponible
        growth: null,
        profitability: null,
        cashFlow: null,
        momentum: null,
        debtLiquidity: null,
    };

    // Calcular nota
    const grade = getGrade(overallScore);

    return {
        overallScore,
        grade,
        categoryScores,
        scoreCoverage,
        asOf: resolvedAsOf,
        facts,
        sectorComparison: sectorData ? {
            sector,
            sectorAverage: {
                value: sectorAverages.value,
                growth: sectorAverages.growth,
                profitability: sectorAverages.profitability,
                cashFlow: sectorAverages.cashFlow,
                momentum: sectorAverages.momentum,
                debtLiquidity: sectorAverages.debtLiquidity,
            },
            vsSector,
        } : null, // null si no hay datos del sector
        reasons: {
            strengths: strengths.slice(0, 8),
            weaknesses: weaknesses.slice(0, 5),
            opportunities: opportunities.slice(0, 3),
            threats: threats.slice(0, 3),
        },
    };
}

export { getGrade };
