/** Deterministic daily-bar indicators. No quote is mixed into historical bars. */
export type TechnicalBar = { date: string; close: number; open?: number | null; high?: number | null; low?: number | null; volume: number | null };
export type ChartRange = '1M' | '6M' | 'YTD' | '1A';
export function cleanBars(history: readonly TechnicalBar[]): TechnicalBar[] {
    const dates = new Map<string, TechnicalBar>();
    for (const bar of history) {
        const epoch = Date.parse(`${bar.date}T00:00:00Z`);
        if (!/^\d{4}-\d{2}-\d{2}$/.test(bar.date) || !Number.isFinite(epoch) || new Date(epoch).toISOString().slice(0, 10) !== bar.date || !Number.isFinite(bar.close) || bar.close <= 0) continue;
        dates.set(bar.date, bar);
    }
    return [...dates.values()].sort((a, b) => a.date.localeCompare(b.date));
}

/**
 * Una sola serie diaria para gráfico, lectura técnica y señales: la
 * serie guardada del snapshot y las velas diarias que el gráfico ya
 * pidió al proveedor (rangos 5A/Máx o serie local insuficiente) son la
 * misma fuente, pero la lectura solo miraba la local. Si la local
 * venía corta o solo con cierres y la remota traía las velas, el
 * gráfico pintaba bien y la lectura decía «sin datos». Se fusiona por
 * fecha prefiriendo la barra con OHLC completo; a igualdad, la remota
 * (lectura más reciente del mismo proveedor). Nunca se mezcla el
 * cierre de una barra con el OHLC de otra.
 */
export function mergeDailyBars(
    local: readonly TechnicalBar[],
    remote: readonly TechnicalBar[],
): TechnicalBar[] {
    if (!remote.length) return cleanBars(local);
    if (!local.length) return cleanBars(remote);
    const byDate = new Map<string, TechnicalBar>();
    for (const bar of cleanBars(local)) byDate.set(bar.date, bar);
    for (const bar of cleanBars(remote)) {
        const current = byDate.get(bar.date);
        if (!current || hasOHLC(bar) || !hasOHLC(current)) byDate.set(bar.date, bar);
    }
    return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

/** Window anchored to the last bar, not to an invented live timestamp. */
export function rangeBars(bars: readonly TechnicalBar[], range: ChartRange): TechnicalBar[] {
    if (!bars.length) return [];
    const end = new Date(`${bars.at(-1)!.date}T00:00:00Z`);
    const start = new Date(end);
    if (range === 'YTD') start.setUTCMonth(0, 1);
    else start.setUTCDate(start.getUTCDate() - (range === '1M' ? 31 : range === '6M' ? 183 : 366));
    return bars.filter((bar) => bar.date >= start.toISOString().slice(0, 10));
}

/** Velas japonesas solo cuando TODAS las barras visibles traen OHLC real
 * (hasOHLC ya rechaza OHLC fabricado o incoherente) y el rango no es
 * intradía: la línea de cierres diaria muestra velas cuando existen OHLC
 * (5-nov-2026). Si una sola barra carece de OHLC, se conserva la línea de
 * cierres para todo el tramo (nunca una mezcla vela/línea a mitad). */
export function preferCandlesticks(bars: readonly TechnicalBar[], hourly: boolean): boolean {
    return !hourly && bars.length > 1 && bars.every(hasOHLC);
}

export function hasOHLC(bar: TechnicalBar): boolean {
    const { open, high, low, close } = bar;
    return [open, high, low].every((v) => typeof v === 'number' && Number.isFinite(v) && v > 0) && high! >= Math.max(open!, close) && low! <= Math.min(open!, close) && high! >= low!;
}

export function dailyPivots(bars: readonly TechnicalBar[]) {
    // Last observed daily bar: reference levels, NOT confirmed turning points.
    const bar = bars.at(-1);
    if (!bar || !hasOHLC(bar)) return [];
    const pivot = (bar.high! + bar.low! + bar.close) / 3;
    const span = bar.high! - bar.low!;
    return [
        { label: 'R2', price: pivot + span, kind: 'resistance' },
        { label: 'R1', price: 2 * pivot - bar.low!, kind: 'resistance' },
        { label: 'S1', price: 2 * pivot - bar.high!, kind: 'support' },
        { label: 'S2', price: pivot - span, kind: 'support' },
    ].filter((level) => level.price > 0);
}

export function sma(bars: readonly TechnicalBar[], period: number): number | null {
    if (!Number.isInteger(period) || period <= 0 || bars.length < period) return null;
    return bars.slice(-period).reduce((sum, bar) => sum + bar.close, 0) / period;
}

/** Tramo contiguo más reciente con OHLC real, terminando en la última barra.
 *  Historiales mixtos (ASTS: cierres antiguos sin OHLC y velas recientes
 *  completas) no deben anular la lectura técnica si el tramo reciente basta;
 *  un hueco en la última barra sí la anula (nunca un tramo caducado). */
export function contiguousOhlcSuffix(bars: readonly TechnicalBar[]): TechnicalBar[] {
    let start = bars.length;
    while (start > 0 && hasOHLC(bars[start - 1])) start -= 1;
    return bars.slice(start);
}

/** Wilder ADX: seed TR/DM with n transitions, then seed ADX with n DX values.
 *  Solo exige OHLC en el tramo contiguo reciente que realmente usa. */
export function adx(input: readonly TechnicalBar[], period = 14): number | null {
    const bars = contiguousOhlcSuffix(input);
    if (!Number.isInteger(period) || period < 2 || bars.length < 2 * period) return null;
    let tr = 0, plus = 0, minus = 0;
    const dx: number[] = [];
    for (let i = 1; i < bars.length; i++) {
        const prev = bars[i - 1], bar = bars[i];
        const up = bar.high! - prev.high!, down = prev.low! - bar.low!;
        const nextTR = Math.max(bar.high! - bar.low!, Math.abs(bar.high! - prev.close), Math.abs(bar.low! - prev.close));
        const nextPlus = up > down && up > 0 ? up : 0;
        const nextMinus = down > up && down > 0 ? down : 0;
        if (i <= period) { tr += nextTR; plus += nextPlus; minus += nextMinus; }
        else { tr = tr - tr / period + nextTR; plus = plus - plus / period + nextPlus; minus = minus - minus / period + nextMinus; }
        if (i >= period) {
            const total = plus + minus;
            dx.push(tr > 0 && total > 0 ? 100 * Math.abs(plus - minus) / total : 0);
        }
    }
    if (dx.length < period) return null;
    let value = dx.slice(0, period).reduce((sum, v) => sum + v, 0) / period;
    for (const v of dx.slice(period)) value = (value * (period - 1) + v) / period;
    return value;
}

/** Compare the latest two non-overlapping 10-session high/low windows. */
export function structure(bars: readonly TechnicalBar[]): 'Alcista' | 'Bajista' | 'Mixta' | 'Sin datos' {
    const sample = bars.slice(-20);
    if (sample.length < 20 || !sample.every(hasOHLC)) return 'Sin datos';
    const previous = sample.slice(0, 10), recent = sample.slice(10);
    const high = (group: TechnicalBar[]) => Math.max(...group.map((bar) => bar.high!));
    const low = (group: TechnicalBar[]) => Math.min(...group.map((bar) => bar.low!));
    if (high(recent) > high(previous) && low(recent) > low(previous)) return 'Alcista';
    if (high(recent) < high(previous) && low(recent) < low(previous)) return 'Bajista';
    return 'Mixta';
}

/** Retracements from the observed low/high of the latest contiguous OHLC
 *  segment, no claimed swing direction. Barras antiguas solo-cierre fuera
 *  del tramo no lo anulan; sin OHLC en la última barra no hay niveles. */
export function fibonacci(input: readonly TechnicalBar[]) {
    const bars = contiguousOhlcSuffix(input);
    if (bars.length < 2) return [];
    const low = Math.min(...bars.map((bar) => bar.low!));
    const high = Math.max(...bars.map((bar) => bar.high!));
    if (high <= low) return [];
    return [0.236, 0.382, 0.5, 0.618, 0.786].map((ratio) => ({ ratio, price: high - (high - low) * ratio }));
}

/* ------------------------------------------------------------------ *
 * Oscillators and weekly aggregation (event-detection building blocks).
 *
 * Every series is aligned with the input bars: index i answers "value at
 * bar i using only bars ≤ i", and holds `null` where the window is short.
 * Nothing is invented: insufficient history is null, never 0.
 *
 * Conventions (each one documented so an event is reproducible):
 * - EMA seeded at the first value, alpha = 2/(period+1) (pandas
 *   ewm(span, adjust=False); matches the `ta` npm/pip libraries exactly).
 * - RSI: Wilder's original (1978): seed = SMA of the first `period`
 *   changes, then Wilder smoothing.
 * - Fast stochastic: %K over 14 bars (flat range HH==LL → 50, neutral),
 *   %D = SMA3 of %K.
 * - Momentum: close − close 10 bars ago (not a rate of change).
 * - KST "short-term" (Pring/StockCharts parameters): ROC 10/15/20/30 in
 *   percent, smoothed with SMA 10/10/10/15, weights 1/2/3/4, signal SMA9.
 * - CCI: typical price, SMA20, mean absolute deviation, constant 0.015.
 * ------------------------------------------------------------------ */

/** EMA over the whole series, seeded at the first value. */
export function emaSeries(values: readonly number[], period: number): number[] {
    if (!Number.isInteger(period) || period <= 0 || values.length === 0) return [];
    const alpha = 2 / (period + 1);
    const out: number[] = [values[0]];
    for (let i = 1; i < values.length; i++) out.push(alpha * values[i] + (1 - alpha) * out[i - 1]);
    return out;
}

export type MacdSeries = { macd: number[]; signal: number[]; histogram: number[] };

/** MACD 12/26/9 over closes (full-length: EMAs are seeded at the first close). */
export function macdSeries(closes: readonly number[], fast = 12, slow = 26, signalPeriod = 9): MacdSeries {
    if (closes.length === 0) return { macd: [], signal: [], histogram: [] };
    const emaFast = emaSeries(closes, fast);
    const emaSlow = emaSeries(closes, slow);
    const macd = emaFast.map((value, i) => value - emaSlow[i]);
    const signal = emaSeries(macd, signalPeriod);
    return { macd, signal, histogram: macd.map((value, i) => value - signal[i]) };
}

/** RSI de Wilder (semilla SMA + suavizado de Wilder); null antes de `period`.
 *  Serie sin movimiento (ganancia y pérdida media 0) = 50 neutro, como el
 *  estocástico en rango plano; 100 solo con ganancias reales y pérdida 0. */
export function rsiSeries(closes: readonly number[], period = 14): (number | null)[] {
    const out: (number | null)[] = new Array(closes.length).fill(null);
    if (!Number.isInteger(period) || period <= 0 || closes.length <= period) return out;
    let avgGain = 0, avgLoss = 0;
    for (let i = 1; i <= period; i++) {
        const change = closes[i] - closes[i - 1];
        if (change > 0) avgGain += change; else avgLoss -= change;
    }
    avgGain /= period; avgLoss /= period;
    out[period] = rsiFromAverages(avgGain, avgLoss);
    for (let i = period + 1; i < closes.length; i++) {
        const change = closes[i] - closes[i - 1];
        avgGain = (avgGain * (period - 1) + Math.max(change, 0)) / period;
        avgLoss = (avgLoss * (period - 1) + Math.max(-change, 0)) / period;
        out[i] = rsiFromAverages(avgGain, avgLoss);
    }
    return out;
}

function rsiFromAverages(avgGain: number, avgLoss: number): number {
    if (avgGain === 0 && avgLoss === 0) return 50;
    if (avgLoss === 0) return 100;
    return 100 - 100 / (1 + avgGain / avgLoss);
}

export type StochasticSeries = { k: (number | null)[]; d: (number | null)[] };

/** Estocástico rápido: %K 14 barras (rango plano → 50), %D = SMA3 de %K.
 *  Una barra sin OHLC anula solo los %K cuya ventana la contiene, nunca los
 *  anteriores: añadir barras sin OHLC no borra valores ya calculados. */
export function stochasticSeries(bars: readonly TechnicalBar[], kPeriod = 14, dPeriod = 3): StochasticSeries {
    const k: (number | null)[] = new Array(bars.length).fill(null);
    const d: (number | null)[] = new Array(bars.length).fill(null);
    for (let i = kPeriod - 1; i < bars.length; i++) {
        let hh = -Infinity, ll = Infinity, complete = true;
        for (let j = i - kPeriod + 1; j <= i; j++) {
            if (!hasOHLC(bars[j])) { complete = false; break; }
            hh = Math.max(hh, bars[j].high!); ll = Math.min(ll, bars[j].low!);
        }
        if (complete) k[i] = hh === ll ? 50 : (100 * (bars[i].close - ll)) / (hh - ll);
    }
    for (let i = dPeriod - 1; i < bars.length; i++) {
        const window = k.slice(i - dPeriod + 1, i + 1);
        if (window.every((value) => value !== null)) d[i] = (window as number[]).reduce((sum, value) => sum + value, 0) / dPeriod;
    }
    return { k, d };
}

/** Williams %R (14): -100 · (máximo − cierre) / (máximo − mínimo); rango plano → -50.
 *  Es el %K del estocástico rápido menos 100, con su misma regla de OHLC completo. */
export function williamsRSeries(bars: readonly TechnicalBar[], period = 14): (number | null)[] {
    return stochasticSeries(bars, period).k.map((value) => (value === null ? null : value - 100));
}

/** Media móvil simple de los cierres; null hasta tener `period` cierres. */
export function smaSeries(closes: readonly number[], period: number): (number | null)[] {
    const out: (number | null)[] = new Array(closes.length).fill(null);
    if (!Number.isInteger(period) || period <= 0) return out;
    let sum = 0;
    for (let i = 0; i < closes.length; i++) {
        sum += closes[i];
        if (i >= period) sum -= closes[i - period];
        if (i >= period - 1) out[i] = sum / period;
    }
    return out;
}

/** Momentum: cierre − cierre de hace `period` barras; null antes. */
export function momentumSeries(closes: readonly number[], period = 10): (number | null)[] {
    const out: (number | null)[] = new Array(closes.length).fill(null);
    if (!Number.isInteger(period) || period <= 0) return out;
    for (let i = period; i < closes.length; i++) out[i] = closes[i] - closes[i - period];
    return out;
}

export type KstSeries = { kst: (number | null)[]; signal: (number | null)[] };

function smaWindow(values: readonly (number | null)[], end: number, period: number): number | null {
    if (end < period - 1) return null;
    let sum = 0;
    for (let i = end - period + 1; i <= end; i++) {
        const value = values[i];
        if (value === null) return null;
        sum += value;
    }
    return sum / period;
}

/** KST corto (Pring/StockCharts): ROC% 10/15/20/30, SMA 10/10/10/15, pesos 1-4, señal SMA9. */
export function kstSeries(
    closes: readonly number[],
    rocPeriods: readonly [number, number, number, number] = [10, 15, 20, 30],
    smaPeriods: readonly [number, number, number, number] = [10, 10, 10, 15],
    signalPeriod = 9,
): KstSeries {
    const n = closes.length;
    const kst: (number | null)[] = new Array(n).fill(null);
    const signal: (number | null)[] = new Array(n).fill(null);
    const smoothed = rocPeriods.map((rocPeriod, idx) => {
        const roc: (number | null)[] = new Array(n).fill(null);
        // Cierre previo 0 (o negativo): sin ROC, nunca Infinity/NaN.
        for (let i = rocPeriod; i < n; i++) roc[i] = closes[i - rocPeriod] > 0 ? 100 * (closes[i] / closes[i - rocPeriod] - 1) : null;
        const out: (number | null)[] = new Array(n).fill(null);
        for (let i = 0; i < n; i++) out[i] = smaWindow(roc, i, smaPeriods[idx]);
        return out;
    });
    for (let i = 0; i < n; i++) {
        const parts = smoothed.map((series) => series[i]);
        if (parts.every((value) => value !== null)) kst[i] = parts.reduce((sum, value, idx) => sum + (idx + 1) * (value as number), 0);
    }
    for (let i = 0; i < n; i++) signal[i] = smaWindow(kst, i, signalPeriod);
    return { kst, signal };
}

/** CCI 20: precio típico, SMA, desviación media absoluta, constante 0.015. */
/** CCI (precio típico, desviación media, constante 0.015). Una barra sin
 *  OHLC anula solo los CCI cuya ventana la contiene, nunca los anteriores. */
export function cciSeries(bars: readonly TechnicalBar[], period = 20, constant = 0.015): (number | null)[] {
    const out: (number | null)[] = new Array(bars.length).fill(null);
    const typical = bars.map((bar) => (hasOHLC(bar) ? (bar.high! + bar.low! + bar.close) / 3 : null));
    for (let i = period - 1; i < bars.length; i++) {
        const window = typical.slice(i - period + 1, i + 1);
        if (window.some((value) => value === null)) continue;
        const complete = window as number[];
        const mean = complete.reduce((sum, value) => sum + value, 0) / period;
        const meanDeviation = complete.reduce((sum, value) => sum + Math.abs(value - mean), 0) / period;
        out[i] = meanDeviation === 0 ? 0 : (complete[complete.length - 1] - mean) / (constant * meanDeviation);
    }
    return out;
}

/**
 * Agrega barras diarias en semanas ISO (lunes-domingo). La fecha de la barra
 * semanal es la de la última sesión de esa semana presente en la serie;
 * open = apertura de la primera sesión, close = cierre de la última,
 * high/low = extremos de las sesiones con OHLC, volumen = suma de los
 * volúmenes conocidos (null solo si ninguno lo es). Sin OHLC no se fabrica.
 */
export function aggregateWeekly(bars: readonly TechnicalBar[]): TechnicalBar[] {
    const weeks = new Map<string, TechnicalBar[]>();
    for (const bar of [...bars].sort((a, b) => a.date.localeCompare(b.date))) {
        const day = new Date(`${bar.date}T00:00:00Z`);
        if (!Number.isFinite(day.getTime())) continue;
        const monday = new Date(day);
        monday.setUTCDate(day.getUTCDate() - ((day.getUTCDay() + 6) % 7));
        const key = monday.toISOString().slice(0, 10);
        const group = weeks.get(key) ?? [];
        group.push(bar);
        weeks.set(key, group);
    }
    return [...weeks.values()].map((group) => {
        const known = (pick: (bar: TechnicalBar) => number | null | undefined) =>
            group.map(pick).filter((value): value is number => typeof value === 'number' && Number.isFinite(value));
        const highs = known((bar) => bar.high);
        const lows = known((bar) => bar.low);
        const volumes = known((bar) => bar.volume);
        return {
            date: group[group.length - 1].date,
            open: group[0].open ?? null,
            high: highs.length ? Math.max(...highs) : null,
            low: lows.length ? Math.min(...lows) : null,
            close: group[group.length - 1].close,
            volume: volumes.length ? volumes.reduce((sum, value) => sum + value, 0) : null,
        };
    }).sort((a, b) => a.date.localeCompare(b.date));
}
