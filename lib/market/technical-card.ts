import type { TranslationKey } from '@/lib/i18n/t';
import { aggregateWeekly, type TechnicalBar } from './technical';
import {
    DAILY_EVENT_WINDOW_BARS, MACD_EVENT_MIN_BARS, WEEKLY_EVENT_WINDOW_BARS,
    isoWeekMonday, summarizeTechnicalEvents,
    type TechnicalEvent, type TechnicalEventKind, type TechnicalEventsSummary,
} from './technical-events';

/** Con menos velas cerradas que el RSI de 14 (+1) no hay ninguna señal fiable: «sin datos», no «sin señales». */
export const MIN_CLOSED_BARS_FOR_SIGNALS = 15;
/** Hasta esta vela el MACD no emite (MACD_EVENT_MIN_BARS es un índice; hacen falta índice + 1 velas). */
export const MACD_BARS_NEEDED = MACD_EVENT_MIN_BARS + 1;

export type TechnicalCardPeriod = 'daily' | 'weekly';
export type TechnicalBalance = 'bullish' | 'bearish' | 'even' | 'none';

export type TechnicalCardPeriodView = {
    period: TechnicalCardPeriod;
    summary: TechnicalEventsSummary;
    /** Velas cerradas realmente usadas en la ventana: min(ventana nominal, velas cerradas disponibles). */
    windowUsed: number;
    /** 'no-data': pocas velas cerradas para calcular (se muestra N/D, nunca 0 señales). */
    state: 'ok' | 'no-data';
    /** Hay señales de otros indicadores pero el MACD aún no puede emitir. */
    shortHistory: boolean;
    balance: TechnicalBalance;
};

export type TechnicalCardView = { daily: TechnicalCardPeriodView; weekly: TechnicalCardPeriodView };

export function technicalBalanceOf(summary: Pick<TechnicalEventsSummary, 'bullish' | 'bearish'>): TechnicalBalance {
    if (summary.bullish === 0 && summary.bearish === 0) return 'none';
    // Un margen de una señal (5-4) no es predominio: declararlo fabricaba
    // la contradicción diario/semanal cuando el otro horizonte iba 4-5.
    if (Math.abs(summary.bullish - summary.bearish) < 2) return 'even';
    return summary.bullish > summary.bearish ? 'bullish' : 'bearish';
}

function periodView(period: TechnicalCardPeriod, bars: readonly TechnicalBar[], confirmedThrough: string): TechnicalCardPeriodView {
    const summary = summarizeTechnicalEvents(bars, confirmedThrough, period === 'daily' ? DAILY_EVENT_WINDOW_BARS : WEEKLY_EVENT_WINDOW_BARS);
    const noData = summary.confirmedBars < MIN_CLOSED_BARS_FOR_SIGNALS;
    return {
        period,
        summary,
        windowUsed: Math.min(summary.windowBars, summary.confirmedBars),
        state: noData ? 'no-data' : 'ok',
        shortHistory: !noData && summary.confirmedBars < MACD_BARS_NEEDED,
        balance: noData ? 'none' : technicalBalanceOf(summary),
    };
}

/**
 * Tarjeta de señales técnicas a partir de las velas diarias YA cargadas
 * (coste 0). `today` (AAAA-MM-DD, fecha de mercado) es exclusivo: la vela de
 * hoy puede moverse y no emite. El semanal se agrega de las diarias y excluye
 * la semana en curso (lunes ISO de `today`).
 */
export function buildTechnicalCard(dailyBars: readonly TechnicalBar[], today: string): TechnicalCardView {
    return {
        daily: periodView('daily', dailyBars, today),
        weekly: periodView('weekly', aggregateWeekly(dailyBars), isoWeekMonday(today)),
    };
}

const EVENT_KEYS: Record<TechnicalEventKind, { alcista: TranslationKey; bajista: TranslationKey }> = {
    macd_signal_cross: { alcista: 'research.chart.techEvMacdUp', bajista: 'research.chart.techEvMacdDown' },
    rsi_band_exit: { alcista: 'research.chart.techEvRsiUp', bajista: 'research.chart.techEvRsiDown' },
    stochastic_zone_cross: { alcista: 'research.chart.techEvStochUp', bajista: 'research.chart.techEvStochDown' },
    momentum_zero_cross: { alcista: 'research.chart.techEvMomentumUp', bajista: 'research.chart.techEvMomentumDown' },
    kst_signal_cross: { alcista: 'research.chart.techEvKstUp', bajista: 'research.chart.techEvKstDown' },
    cci_band_exit: { alcista: 'research.chart.techEvCciUp', bajista: 'research.chart.techEvCciDown' },
    williams_band_exit: { alcista: 'research.chart.techEvWilliamsUp', bajista: 'research.chart.techEvWilliamsDown' },
    ma_cross_short: { alcista: 'research.chart.techEvMaShortUp', bajista: 'research.chart.techEvMaShortDown' },
    ma_cross_long: { alcista: 'research.chart.techEvMaLongUp', bajista: 'research.chart.techEvMaLongDown' },
};

export function technicalEventKey(event: Pick<TechnicalEvent, 'kind' | 'direction'>): TranslationKey {
    return EVENT_KEYS[event.kind][event.direction];
}

export type TechnicalContradiction = {
    dailyBalance: TechnicalBalance;
    weeklyBalance: TechnicalBalance;
    dailyBullish: number;
    dailyBearish: number;
    weeklyBullish: number;
    weeklyBearish: number;
    dailyObservedUntil: string;
    weeklyObservedUntil: string;
};

/**
 * Diario y semanal en direcciones opuestas: la tarjeta enseñaba un solo
 * periodo por pestaña y la contradicción solo se veía alternando, sin
 * síntesis ni fechas. Devuelve la contradicción con recuentos y fecha de
 * velas de cada horizonte para pintarla en una línea; sin contradicción
 * (o sin datos en un horizonte) devuelve null y no se añade ruido.
 */
export function technicalContradiction(card: TechnicalCardView): TechnicalContradiction | null {
    const { daily, weekly } = card;
    if (daily.state !== 'ok' || weekly.state !== 'ok') return null;
    const opposite =
        (daily.balance === 'bullish' && weekly.balance === 'bearish') ||
        (daily.balance === 'bearish' && weekly.balance === 'bullish');
    if (!opposite) return null;
    const dailyObservedUntil = daily.summary.observedUntil;
    const weeklyObservedUntil = weekly.summary.observedUntil;
    if (!dailyObservedUntil || !weeklyObservedUntil) return null;
    return {
        dailyBalance: daily.balance,
        weeklyBalance: weekly.balance,
        dailyBullish: daily.summary.bullish,
        dailyBearish: daily.summary.bearish,
        weeklyBullish: weekly.summary.bullish,
        weeklyBearish: weekly.summary.bearish,
        dailyObservedUntil,
        weeklyObservedUntil,
    };
}
