'use client';

import { useEffect, useMemo, useState } from 'react';
import { CanonicalFairValueInline } from '@/components/research/CanonicalFairValueInline';
import { fetchHoldingSignals } from '@/lib/portfolio/holding-signals-fetch';
import {
    dcaLevelText,
    fairValueGapAbsenceReason,
    fairValueGapPercent,
    type HoldingSignals,
    type HoldingSignalsWithFailures,
} from '@/lib/portfolio/holding-signals';
import { useLocale, useT, useFormat } from '@/lib/i18n/client';
import { cn } from '@/lib/utils';
import { readableInk } from '@/lib/dca/readable-ink';

const EMPTY_SIGNALS: HoldingSignals = { fairValues: {}, fairValueAbsences: {}, dca: null };

/**
 * Señales de posiciones con su estado de lectura:
 * el fallo de CADA mitad va por separado. Antes el fallo se degradaba a
 * señales vacías y /inicio pintaba «Sin nivel / Sin valor justo» como si el
 * dato no existiera, mientras /portfolio —con la misma fuente, cargada
 * cuando el servicio ya respondía— sí mostraba el valor justo (UBER 164,69
 * US$, BN 16,55 US$). Y un 503 del motor de valores justos borraba también
 * el nivel DCA (allSettled sin banderas). Con las banderas por mitad, cada
 * dato dice «no se pudo cargar» solo cuando SU lectura falló.
 */
export type HoldingSignalsState = {
  signals: HoldingSignals | null;
  /** Fallo de la mitad de valores justos (lectura o motor). */
  fairValuesFailed: boolean;
  /** Fallo de la mitad DCA (lectura o motor). */
  dcaFailed: boolean;
};

/** Pide UNA vez el nivel DCA y el valor justo de todas las posiciones visibles.
 *  null mientras carga; nunca lanza (cada mitad degrada por su cuenta). */
export function useHoldingSignalsState(symbols: string[]): HoldingSignalsState {
    const key = useMemo(() => Array.from(new Set(symbols.map((s) => s.toUpperCase()))).sort().join(','), [symbols]);
    // Se guarda con su clave: si cambian las posiciones, la lectura vieja no se pinta.
    const [loaded, setLoaded] = useState<{ key: string; value: HoldingSignalsWithFailures } | null>(null);
    useEffect(() => {
        if (!key) return;
        let cancelled = false;
        fetchHoldingSignals(key.split(','))
            .then((value) => {
                if (!cancelled) setLoaded({ key, value });
            })
            .catch(() => {
                if (!cancelled) setLoaded({ key, value: { ...EMPTY_SIGNALS, fairValuesFailed: true, dcaFailed: true } });
            });
        return () => {
            cancelled = true;
        };
    }, [key]);
    // Estado memoizado: las filas reciben el objeto entero y su memo rompería
    // si cada render del padre creara uno nuevo.
    return useMemo<HoldingSignalsState>(() => {
        if (!key) return { signals: EMPTY_SIGNALS, fairValuesFailed: false, dcaFailed: false };
        if (!loaded || loaded.key !== key) return { signals: null, fairValuesFailed: false, dcaFailed: false };
        const { fairValues, fairValueAbsences, dca, fairValuesFailed, dcaFailed } = loaded.value;
        return { signals: { fairValues, fairValueAbsences: fairValueAbsences ?? {}, dca }, fairValuesFailed, dcaFailed };
    }, [key, loaded]);
}

export function useHoldingSignals(symbols: string[]): HoldingSignals | null {
    return useHoldingSignalsState(symbols).signals;
}

/** Chip del nivel DCA: color de la zona del motor o «Sin nivel» gris.
 *  Con `failed`, no finge que no hay nivel: dice que no se pudo cargar. */
export function DcaLevelChip({ symbol, signals, failed = false }: { symbol: string; signals: HoldingSignals | null; failed?: boolean }) {
    const ti = useT();
    const locale = useLocale();
    const f = useFormat();
    if (signals === null) return <span className="text-xs text-gray-500">…</span>;
    if (failed) return <span className="text-xs text-gray-500" title={ti('portfolio.holdingSignals.signalsUnavailableTitle')}>{ti('portfolio.holdingSignals.signalsUnavailable')}</span>;
    const level = signals.dca?.[symbol.toUpperCase()] ?? null;
    const title = signals.dca === null
        ? ti('portfolio.holdingSignals.dcaNotEvaluated')
        : level
          ? ti('portfolio.holdingSignals.dcaTitle')
            + (level.signalDate ? ti('portfolio.holdingSignals.dcaTitleDate', { date: f.formatMarketDate(level.signalDate) }) : '')
            + (level.forming ? ti('portfolio.holdingSignals.dcaTitleForming') : '')
          : ti('portfolio.holdingSignals.dcaNotEvaluated');
    return (
        <span
            className={cn(
                'inline-flex shrink-0 items-center rounded border px-1.5 py-0.5 text-xs font-semibold',
                level ? 'border-transparent' : 'border-gray-700 text-gray-500',
            )}
            style={level?.color ? { backgroundColor: level.color, color: readableInk(level.color, level.fg) } : undefined}
            title={title}
        >
            {dcaLevelText(level, locale)}
        </span>
    );
}

/** Valor justo único con su fuente y, si la divisa cuadra, el margen frente al precio.
 *  Con `failed`, no finge que no hay valor justo: dice que no se pudo cargar. */
export function FairValueLine({
    symbol,
    price,
    priceCurrency,
    signals,
    failed = false,
}: {
    symbol: string;
    price: number | null;
    priceCurrency: string | null;
    signals: HoldingSignals | null;
    failed?: boolean;
}) {
    const ti = useT();
    const locale = useLocale();
    const f = useFormat();
    if (signals === null) return <span className="text-xs text-gray-500">…</span>;
    if (failed) return <span className="text-xs text-gray-500" title={ti('portfolio.holdingSignals.signalsUnavailableTitle')}>{ti('portfolio.holdingSignals.signalsUnavailable')}</span>;
    const fair = signals.fairValues[symbol.toUpperCase()];
    // Sin valor justo: estado honesto y útil, no un guion mudo. El motivo
    // del backend (sin tesis, inputs que faltan, cuarentena) se lee en la
    // propia tarjeta; antes solo vivía en un title y la posición sin
    // cifra se veía como tarjeta vacía.
    if (!fair) {
        const absence = signals.fairValueAbsences?.[symbol.toUpperCase()];
        const reason = absence?.reason ?? ti('portfolio.holdingSignals.noFairValueTitle');
        return (
            <span className="block min-w-0 text-right" data-testid="fair-value-absence">
                <span className="block text-xs font-medium text-gray-400">{ti('portfolio.holdingSignals.noFairValue')}</span>
                <span className="mt-0.5 block text-xs leading-snug text-gray-500">{reason}</span>
            </span>
        );
    }
    const gap = fairValueGapPercent(price, priceCurrency, fair);
    // Sin margen, la fila dice por qué (misma puerta que lo retiene): una
    // cifra pelada junto a filas con «(+X % vs precio)» se leía como hueco.
    // En cuarentena o con aviso de banda el motivo ya va en su línea.
    const gapAbsence = gap === null ? fairValueGapAbsenceReason(price, priceCurrency, fair) : null;
    const quarantined = !fair.publishable && Boolean(fair.plausibilityWarning)
        && (fair.plausibilityWarning?.ratioToPrice == null
            || fair.plausibilityWarning.ratioToPrice < 0.2
            || fair.plausibilityWarning.ratioToPrice > 5);
    // En cuarentena ni el aviso con el ratio: el motivo ya va en la línea.
    const plausibility = quarantined ? null : fair.plausibilityWarning;
    const ratio = (value: number) => f.formatNumber(value, { maximumFractionDigits: 2 });
    return (
        <div className="min-w-0">
        <CanonicalFairValueInline
            align="right"
            asOf={fair.asOf}
            compact
            currency={fair.currency}
            label={fair.label}
            locale={locale}
            publishable={fair.publishable}
            plausibilityWarning={Boolean(fair.plausibilityWarning)}
            quarantined={quarantined}
            source={fair.source}
            stale={fair.stale}
            upsideContextLabel={ti('portfolio.holdingSignals.vsPrice')}
            upsidePct={gap}
            value={fair.value}
            warnings={fair.warnings}
        />
        {gapAbsence && !quarantined && !plausibility ? (
            <p className="mt-0.5 text-right text-xs font-medium text-muted-foreground" data-testid="fair-value-no-margin-reason">
                {ti(({
                    indicative: 'portfolio.holdingSignals.noMarginIndicative',
                    stale: 'portfolio.holdingSignals.noMarginStale',
                    'out-of-band': 'portfolio.holdingSignals.noMarginOutOfBand',
                    currency: 'portfolio.holdingSignals.noMarginCurrency',
                    'no-price': 'portfolio.holdingSignals.noMarginNoPrice',
                } as const)[gapAbsence])}
            </p>
        ) : null}
        {plausibility ? (
            <p className="mt-0.5 text-right text-xs font-medium text-muted-foreground" title={plausibility.message} data-testid="fair-value-plausibility-warning">
                {plausibility.ratioToPrice !== null && plausibility.band
                    ? ti('portfolio.holdingSignals.plausibilityWarning', {
                        ratio: ratio(plausibility.ratioToPrice),
                        low: ratio(plausibility.band[0]),
                        high: ratio(plausibility.band[1]),
                    })
                    : ti('portfolio.holdingSignals.plausibilityWarningGeneric')}
            </p>
        ) : null}
        </div>
    );
}
