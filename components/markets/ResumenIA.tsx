'use client';

import { useState } from 'react';
import { useFormat, useT } from '@/lib/i18n/client';
import { generarResumenIA, type GenerarResumenResult } from '@/lib/actions/resumenes-sesion.actions';
import type { ResumenSlot } from '@/lib/market/resumenes-sesion';

/**
 * Redacción IA del resumen vigente, solo a petición: cargar la página
 * no gasta cuota. Si el Cerebro está en pausa se muestra el motivo tal
 * cual lo declara el servidor, con la fecha de vuelta si se conoce.
 */
export function ResumenIA({ slot, pausaInicial = null }: {
    slot: ResumenSlot;
    /** Pausa ya conocida al cargar (sonda de disponibilidad): se declara
        de entrada, sin invitar a generar para descubrirla. */
    pausaInicial?: { resetsAt: string | null } | null;
}) {
    const t = useT();
    const fmt = useFormat();
    const [resultado, setResultado] = useState<GenerarResumenResult | null>(
        pausaInicial ? { estado: 'en_pausa', reason: 'quota', resetsAt: pausaInicial.resetsAt } : null,
    );
    const [generando, setGenerando] = useState(false);

    async function generar() {
        setGenerando(true);
        try {
            setResultado(await generarResumenIA(slot));
        } catch {
            setResultado({ estado: 'error' });
        } finally {
            setGenerando(false);
        }
    }

    // IA degradada/en pausa conocida al cargar: una línea honesta, no una
    // tarjeta entera invitando a generar lo que no puede generar. El
    // resumen de datos de arriba sigue siendo el contenido útil.
    if (pausaInicial && resultado?.estado === 'en_pausa') {
        return (
            <p role="status" className="mt-4 text-sm text-gray-400">
                {t('markets.resumenes.iaTitulo')}: {t('markets.resumenes.iaEnPausa')}
                {resultado.resetsAt ? (
                    <> {t('markets.resumenes.iaVuelve', {
                        date: fmt.formatUserDate(resultado.resetsAt, { day: 'numeric', month: 'long' }),
                    })}</>
                ) : null}
            </p>
        );
    }
    return (
        <section aria-label={t('markets.resumenes.iaTitulo')} className="mt-4 rounded-xl border border-gray-800 bg-surface-1 p-4">
            <h2 className="text-sm font-semibold text-gray-200">{t('markets.resumenes.iaTitulo')}</h2>
            {resultado?.estado === 'ok' ? (
                <>
                    <div className="mt-3 space-y-3 text-sm leading-relaxed text-gray-200">
                        {resultado.texto.split(/\n{2,}/).map((parrafo, i) => (
                            <p key={i}>{parrafo}</p>
                        ))}
                    </div>
                    {resultado.fuentes > 0 ? (
                        <p className="mt-3 text-sm text-gray-400">
                            {t('markets.resumenes.iaFuentes', { count: resultado.fuentes })}
                        </p>
                    ) : null}
                </>
            ) : resultado?.estado === 'en_pausa' ? (
                <p className="mt-3 text-sm leading-relaxed text-gray-300">
                    {t('markets.resumenes.iaEnPausa')}
                    {resultado.resetsAt ? (
                        <> {t('markets.resumenes.iaVuelve', {
                            date: fmt.formatUserDate(resultado.resetsAt, { day: 'numeric', month: 'long' }),
                        })}</>
                    ) : null}
                </p>
            ) : (
                <>
                    {resultado?.estado === 'error' ? (
                        <p className="mt-3 text-sm text-gray-300">{t('markets.resumenes.iaError')}</p>
                    ) : null}
                    <button
                        type="button"
                        onClick={generar}
                        disabled={generando}
                        className="mt-3 inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-4 text-sm font-medium text-gray-100 transition hover:border-teal-400/40 hover:text-teal-300 disabled:opacity-60"
                    >
                        {generando ? t('markets.resumenes.iaGenerando') : t('markets.resumenes.iaGenerar')}
                    </button>
                </>
            )}
        </section>
    );
}
