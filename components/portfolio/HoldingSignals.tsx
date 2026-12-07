'use client';

import { useEffect, useMemo, useState } from 'react';
import { CanonicalFairValueInline } from '@/components/research/CanonicalFairValueInline';
import { fetchHoldingSignals } from '@/lib/portfolio/holding-signals-fetch';
import {
    dcaLevelText,
    fairValueGapPercent,
    type HoldingSignals,
} from '@/lib/portfolio/holding-signals';
import { useLocale, useT, useFormat } from '@/lib/i18n/client';
import { cn } from '@/lib/utils';
import { readableInk } from '@/lib/dca/readable-ink';

const EMPTY_SIGNALS: HoldingSignals = { fairValues: {}, dca: null };

/** Pide UNA vez el nivel DCA y el valor justo de todas las posiciones visibles.
 *  null mientras carga; nunca lanza (cada mitad degrada por su cuenta). */
export function useHoldingSignals(symbols: string[]): HoldingSignals | null {
    const key = useMemo(() => Array.from(new Set(symbols.map((s) => s.toUpperCase()))).sort().join(','), [symbols]);
    // Se guarda con su clave: si cambian las posiciones, la lectura vieja no se pinta.
    const [loaded, setLoaded] = useState<{ key: string; value: HoldingSignals } | null>(null);
    useEffect(() => {
        if (!key) return;
        let cancelled = false;
        fetchHoldingSignals(key.split(','))
            .then((value) => {
                if (!cancelled) setLoaded({ key, value });
            })
            .catch(() => {
                if (!cancelled) setLoaded({ key, value: EMPTY_SIGNALS });
            });
        return () => {
            cancelled = true;
        };
    }, [key]);
    if (!key) return EMPTY_SIGNALS;
    return loaded?.key === key ? loaded.value : null;
}

/** Chip del nivel DCA: color de la zona del motor o «Sin nivel» gris. */
export function DcaLevelChip({ symbol, signals }: { symbol: string; signals: HoldingSignals | null }) {
    const ti = useT();
    const locale = useLocale();
    const f = useFormat();
    if (signals === null) return <span className="text-xs text-gray-500">…</span>;
    const level = signals.dca?.[symbol.toUpperCase()] ?? null;
    const title = signals.dca === null
        ? ti('portfolio.holdingSignals.dcaInactive')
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

/** Valor justo único con su fuente y, si la divisa cuadra, el margen frente al precio. */
export function FairValueLine({
    symbol,
    price,
    priceCurrency,
    signals,
}: {
    symbol: string;
    price: number | null;
    priceCurrency: string | null;
    signals: HoldingSignals | null;
}) {
    const ti = useT();
    const locale = useLocale();
    if (signals === null) return <span className="text-xs text-gray-500">…</span>;
    const fair = signals.fairValues[symbol.toUpperCase()];
    if (!fair) return <span className="text-xs text-gray-500" title={ti('portfolio.holdingSignals.noFairValueTitle')}>{ti('portfolio.holdingSignals.noFairValue')}</span>;
    const gap = fairValueGapPercent(price, priceCurrency, fair);
    return (
        <CanonicalFairValueInline
            align="right"
            asOf={fair.asOf}
            compact
            currency={fair.currency}
            label={fair.label}
            locale={locale}
            publishable={fair.publishable}
            source={fair.source}
            stale={fair.stale}
            upsideContextLabel={ti('portfolio.holdingSignals.vsPrice')}
            upsidePct={gap}
            value={fair.value}
            warnings={fair.warnings}
        />
    );
}
