'use client';

import { useEffect, useState, type ReactNode } from 'react';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { canonicalPer, type AdrBasis } from '@/lib/research/canonical-metrics';
import { headerPriceOf } from '@/lib/research/analyst-upside';
import { quoteObservationLabel, type ExtendedQuote } from '@/lib/market/extended-quote';

/**
 * PER (TTM) del pie de «Última tesis» con recuperación en cliente.
 *
 * El valor de servidor depende de la cotización de cabecera leída en SSR
 * con tope de 6 s: en arranque frío del motor esa lectura expiraba, el
 * cliente sí traía el precio para la cabecera segundos después, pero el
 * PER quedaba en «N/D · No se pudo consultar el PER» para siempre
 * (persistente hasta recargar). Aquí, solo cuando el servidor no trajo
 * valor Y hay BPA TTM positivo que dividir, se reintenta la MISMA
 * cotización extendida de la cabecera (con una segunda oportunidad tras
 * 5 s, cuando el motor ya despertó) y se calcula el mismo PER canónico.
 * Con BPA <= 0 no hay PER que recuperar: el motivo ya viene explicado
 * del servidor (pérdidas) y no se pide nada.
 */
export function LiveCanonicalPer({
    symbol,
    initialValue,
    initialNote,
    eps,
    adr,
    epsPeriodEndNote,
    children,
}: {
    /** Símbolo de cotización del listado (el mismo de la cabecera). */
    symbol: string | null;
    initialValue: number | null;
    initialNote: string | null;
    eps: { value: number; currency: string } | null;
    adr: AdrBasis;
    /** Nota «Cotización de la ficha / BPA (TTM) hasta {fecha}» ya traducida. */
    epsPeriodEndNote: string | null;
    /** Filas hermanas del mismo <dl> (p. ej. «Modelo»), renderizadas en servidor. */
    children?: ReactNode;
}) {
    const t = useT();
    const locale = useLocale();
    const fmt = useFormat();
    const [recovered, setRecovered] = useState<{ value: number; note: string | null } | null>(null);
    const needsRecovery = initialValue === null && symbol !== null && eps !== null && eps.value > 0 && adr !== 'unknown';

    useEffect(() => {
        if (!needsRecovery || !symbol || !eps) return;
        let disposed = false;
        const controller = new AbortController();
        const attempt = async (): Promise<boolean> => {
            try {
                const response = await fetch(`/api/companies/${encodeURIComponent(symbol)}/extended-quote`, {
                    cache: 'no-store',
                    signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
                });
                if (!response.ok) return false;
                const quote = await response.json() as ExtendedQuote;
                const price = headerPriceOf(quote);
                const value = price ? canonicalPer(price, eps, adr) : null;
                if (value === null || disposed) return false;
                setRecovered({
                    value,
                    note: [epsPeriodEndNote, quoteObservationLabel(quote, locale)].filter(Boolean).join(' · ') || null,
                });
                return true;
            } catch {
                return false;
            }
        };
        let timer: number | undefined;
        void attempt().then((ok) => {
            // Segunda oportunidad: el primer intento puede pillar el motor
            // aún despertando; a los 5 s la cabecera ya suele tener precio.
            if (!ok && !disposed) timer = window.setTimeout(() => { void attempt(); }, 5000);
        });
        return () => {
            disposed = true;
            controller.abort();
            if (timer !== undefined) window.clearTimeout(timer);
        };
        // eps/adr son datos de servidor estables para esta ficha; la
        // recuperación se ata al símbolo, no a la identidad del objeto.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [needsRecovery, symbol]);

    const value = recovered?.value ?? initialValue;
    const note = recovered ? recovered.note : initialNote;
    return (
        <>
            <dl className="mt-3 flex flex-wrap items-baseline gap-x-6 gap-y-1 text-sm">
                <div className="flex items-baseline gap-1.5">
                    <dt className="text-gray-500">{t('research.fichaPerTtm')}</dt>
                    <dd className="font-semibold tabular-nums text-gray-100">
                        {value !== null ? `${fmt.formatNumber(value, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}x` : fmt.na}
                    </dd>
                </div>
                {children}
            </dl>
            {note ? <p className="mt-1 text-xs text-gray-500">{note}</p> : null}
        </>
    );
}
