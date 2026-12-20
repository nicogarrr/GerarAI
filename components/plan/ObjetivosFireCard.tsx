'use client';

/**
 * Objetivos FIRE y rebalanceo a pesos objetivo (tras
 * `OBJETIVOS_FIRE_ENABLED`, apagado por defecto). Investigación con
 * supuestos editables tras la (i): no es asesoramiento y no emite
 * órdenes. El patrimonio es el valor real de la cartera (la misma base
 * neta que Inicio/Cartera vía drift) y las desviaciones solo existen con
 * un plan guardado; gasto, tasa de retirada y rentabilidad son siempre
 * supuestos editables sin guardar. Sin plan guardado, aportación y
 * horizonte también son valores de ejemplo: cada bloque que los usa lo
 * declara («simulación sin guardar») para que un objetivo derivado de
 * defaults (24.000 € / 4 % = 600.000 €) no se lea como el plan de la
 * persona. Con plan, aportación/horizonte parten de lo guardado y si se
 * editan la etiqueta pasa a «sin guardar».
 */

import { useMemo, useState } from 'react';
import { Info } from 'lucide-react';

import { Stat } from '@/components/ui/stat';
import { useFormat, useT } from '@/lib/i18n/client';
import { calcularFire, filasRebalanceo } from '@/lib/plan/objetivos-fire';

export interface ObjetivosFireCardProps {
    patrimonio: number;
    currency: string;
    aportacionMensualInicial: number;
    horizonteAnosInicial: number;
    /** Hay un plan guardado: solo entonces hay pesos objetivo reales. */
    planGuardado?: boolean;
    /** La aportación inicial viene del plan guardado (no un default). */
    aportacionGuardada?: boolean;
    /** El horizonte inicial viene del plan guardado (no un default). */
    horizonteGuardado?: boolean;
    deviations: { label?: unknown; current_pct?: unknown; target_pct?: unknown; band_pct?: unknown }[];
}

function Campo({
    label,
    value,
    onChange,
    step,
}: {
    label: string;
    value: string;
    onChange: (value: string) => void;
    step: string;
}) {
    return (
        <label className="flex min-w-0 flex-col gap-1 text-sm text-gray-300">
            {label}
            <input
                type="number"
                inputMode="decimal"
                min="0"
                step={step}
                value={value}
                onChange={(event) => onChange(event.target.value)}
                className="min-h-11 rounded-lg border border-gray-700 bg-gray-900 px-3 py-2 text-gray-100"
            />
        </label>
    );
}

export function ObjetivosFireCard({
    patrimonio,
    currency,
    aportacionMensualInicial,
    horizonteAnosInicial,
    planGuardado = false,
    aportacionGuardada = false,
    horizonteGuardado = false,
    deviations,
}: ObjetivosFireCardProps) {
    const ti = useT();
    const f = useFormat();
    const [gastoAnual, setGastoAnual] = useState('24000');
    const [tasaRetirada, setTasaRetirada] = useState('4');
    const [rentabilidad, setRentabilidad] = useState('5');
    const [aportacion, setAportacion] = useState(String(Math.max(0, Math.round(aportacionMensualInicial))));
    const [horizonte, setHorizonte] = useState(String(Math.max(1, Math.round(horizonteAnosInicial) || 20)));

    const resultado = useMemo(
        () =>
            calcularFire({
                patrimonio,
                gastoAnual: Number(gastoAnual),
                tasaRetiradaPct: Number(tasaRetirada),
                aportacionMensual: Number(aportacion),
                rentabilidadAnualPct: Number(rentabilidad),
                horizonteAnos: Number(horizonte),
            }),
        [patrimonio, gastoAnual, tasaRetirada, aportacion, rentabilidad, horizonte],
    );
    // Sin plan guardado no hay pesos objetivo de la persona: un rebalanceo
    // calculado sobre desviaciones ajenas/vacías se leería como su plan.
    const filas = useMemo(
        () => (planGuardado ? filasRebalanceo(deviations, patrimonio) : []),
        [planGuardado, deviations, patrimonio],
    );
    const pct = (value: number) => f.formatPercent(value, { fromRatio: false, digits: 1 });
    const horizonteNum = Number(horizonte);
    // Años más allá del horizonte elegido no son una fecha útil («91 años»
    // con 0 €/mes y horizonte de 20): se leen como «más de {horizonte}» y la
    // conclusión accionable es la aportación necesaria en ese plazo.
    const anosTexto = (anos: number | null) =>
        anos === null || anos > horizonteNum
            ? ti('plan.objetivos.beyondHorizon', { years: horizonte })
            : String(anos);
    const llegaEnHorizonte = resultado !== null && !resultado.alcanzado
        && resultado.anosHastaObjetivo !== null
        && resultado.anosHastaObjetivo <= horizonteNum;
    // Origen de las cifras, bloque a bloque. Gasto/tasa/rentabilidad nunca
    // se guardan en el plan, así que la proyección es siempre una
    // simulación; lo que cambia es si aportación/horizonte son los
    // guardados, valores de ejemplo o una edición aún sin guardar.
    const aportacionSinGuardar = !aportacionGuardada
        || Number(aportacion) !== Math.max(0, Math.round(aportacionMensualInicial));
    const horizonteSinGuardar = !horizonteGuardado
        || Number(horizonte) !== (Math.max(1, Math.round(horizonteAnosInicial) || 20));
    const etiquetaSimulacion = !planGuardado
        ? ti('plan.objetivos.simulationExample')
        : aportacionSinGuardar || horizonteSinGuardar
            ? ti('plan.objetivos.simulationEdited')
            : ti('plan.objetivos.simulationSavedInputs');
    const etiquetaBloque = (testId: string) => (
        <p
            data-testid={testId}
            className="mt-3 inline-flex rounded-full border border-amber-700/60 bg-amber-950/40 px-2.5 py-1 text-sm font-medium text-amber-200"
        >
            {etiquetaSimulacion}
        </p>
    );
    // Supuestos editables tras la conclusión: en móvil la primera pantalla
    // es el resultado accionable, no cinco campos.
    const supuestos = (
        <div>
            {etiquetaBloque('objetivos-etiqueta-supuestos')}
            <p className="mt-2 text-sm text-gray-400">
                {aportacionGuardada && !aportacionSinGuardar
                    ? ti('plan.objetivos.contributionSaved')
                    : ti('plan.objetivos.contributionExample')}
                {' · '}
                {horizonteGuardado && !horizonteSinGuardar
                    ? ti('plan.objetivos.horizonSaved')
                    : ti('plan.objetivos.horizonExample')}
            </p>
            <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-5">
                <Campo label={ti('plan.objetivos.annualSpend', { currency })} value={gastoAnual} onChange={setGastoAnual} step="500" />
                <Campo label={ti('plan.objetivos.withdrawalRate')} value={tasaRetirada} onChange={setTasaRetirada} step="0.25" />
                <Campo label={ti('plan.objetivos.monthlyContribution', { currency })} value={aportacion} onChange={setAportacion} step="50" />
                <Campo label={ti('plan.objetivos.expectedReturn')} value={rentabilidad} onChange={setRentabilidad} step="0.5" />
                <Campo label={ti('plan.objetivos.horizonYears')} value={horizonte} onChange={setHorizonte} step="1" />
            </div>
        </div>
    );

    return (
        <section
            aria-label={ti('plan.objetivos.title')}
            className="rounded-xl border border-gray-800 bg-gray-900/40 p-4"
        >
            <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-gray-100">{ti('plan.objetivos.title')}</h2>
                <details className="group relative">
                    <summary
                        aria-label={ti('plan.objetivos.assumptionsLabel')}
                        className="flex size-8 cursor-pointer list-none items-center justify-center rounded-full text-gray-400 hover:text-gray-200 [&::-webkit-details-marker]:hidden"
                    >
                        <Info className="size-4" aria-hidden="true" />
                    </summary>
                    <p className="absolute left-0 z-10 mt-1 w-80 max-w-[80vw] rounded-lg border border-gray-700 bg-gray-900 p-3 text-sm text-gray-300 shadow-lg">
                        {ti('plan.objetivos.assumptions')}
                    </p>
                </details>
            </div>
            {!planGuardado ? (
                <p data-testid="objetivos-sin-plan" className="mt-2 text-sm text-gray-300">
                    {ti('plan.objetivos.noSavedPlan')}
                </p>
            ) : null}

            {resultado ? (
                <>
                    {etiquetaBloque('objetivos-etiqueta-resultado')}
                    {!resultado.alcanzado ? (
                        <p data-testid="objetivos-resumen" className="mt-3 text-sm text-gray-200">
                            {llegaEnHorizonte
                                ? ti('plan.objetivos.onTrack', {
                                    monthly: f.formatMoney(Number(aportacion), currency),
                                    years: String(resultado.anosHastaObjetivo),
                                    horizon: horizonte,
                                })
                                : ti('plan.objetivos.shortfall', {
                                    monthly: f.formatMoney(Number(aportacion), currency),
                                    years: horizonte,
                                    required: f.formatMoney(resultado.aportacionNecesariaMensual, currency),
                                })}
                        </p>
                    ) : null}
                    <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
                        <Stat size="sm" label={ti('plan.objetivos.target')} value={f.formatMoney(resultado.objetivo, currency)} />
                        <Stat
                            size="sm"
                            label={ti('plan.objetivos.progress')}
                            value={pct(resultado.progresoPct)}
                            hint={resultado.alcanzado ? ti('plan.objetivos.reached') : ti('plan.objetivos.remaining', { amount: f.formatMoney(resultado.falta, currency) })}
                        />
                        <Stat
                            size="sm"
                            label={ti('plan.objetivos.requiredMonthly')}
                            value={f.formatMoney(resultado.aportacionNecesariaMensual, currency)}
                        />
                        <Stat
                            size="sm"
                            label={ti('plan.objetivos.yearsToTarget')}
                            value={anosTexto(resultado.anosHastaObjetivo)}
                        />
                    </div>
                    {supuestos}
                    <div className="mt-4">
                        {etiquetaBloque('objetivos-etiqueta-escenarios')}
                        <table className="w-full text-left text-[13px] sm:text-sm">
                            <thead>
                                <tr className="text-gray-400">
                                    <th scope="col" className="py-2 pr-3 font-medium">{ti('plan.objetivos.scenario')}</th>
                                    <th scope="col" className="py-2 pr-3 font-medium">{ti('plan.objetivos.projected')}</th>
                                    <th scope="col" className="py-2 font-medium">{ti('plan.objetivos.yearsToTarget')}</th>
                                </tr>
                            </thead>
                            <tbody className="text-gray-200">
                                {resultado.escenarios.map((escenario) => (
                                    <tr key={escenario.rentabilidadAnualPct} className="border-t border-gray-800">
                                        <td className="py-2 pr-3">{pct(escenario.rentabilidadAnualPct)}</td>
                                        <td className="py-2 pr-3">{f.formatMoney(escenario.patrimonioProyectado, currency)}</td>
                                        <td className="py-2">{anosTexto(escenario.anosHastaObjetivo)}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </>
            ) : (
                <>
                    {supuestos}
                    <p className="mt-4 text-sm text-gray-400">{ti('plan.objetivos.invalidInputs')}</p>
                </>
            )}

            {filas.length > 0 ? (
                <div className="mt-6">
                    <h3 className="text-sm font-semibold text-gray-100">{ti('plan.objetivos.rebalanceTitle')}</h3>
                    <p data-testid="objetivos-etiqueta-rebalanceo" className="mt-1 text-sm text-gray-400">
                        {ti('plan.objetivos.rebalanceSaved')}
                    </p>
                    <div className="mt-2">
                        <table className="w-full text-left text-[13px] sm:text-sm">
                            <thead>
                                <tr className="text-gray-400">
                                    <th scope="col" className="py-2 pr-3 font-medium">{ti('plan.objetivos.asset')}</th>
                                    <th scope="col" className="py-2 pr-3 font-medium">{ti('plan.objetivos.currentWeight')}</th>
                                    <th scope="col" className="py-2 pr-3 font-medium">{ti('plan.objetivos.targetWeight')}</th>
                                    <th scope="col" className="py-2 font-medium">{ti('plan.objetivos.adjustment')}</th>
                                </tr>
                            </thead>
                            <tbody className="text-gray-200">
                                {filas.map((fila) => (
                                    <tr key={fila.label} className="border-t border-gray-800">
                                        <td className="py-2 pr-3">{fila.label}</td>
                                        <td className="py-2 pr-3">{pct(fila.currentPct)}</td>
                                        <td className="py-2 pr-3">{pct(fila.targetPct)}</td>
                                        <td className="py-2">
                                            {fila.withinBand
                                                ? ti('plan.objetivos.withinBand')
                                                : `${fila.ajuste > 0 ? ti('plan.objetivos.buy') : ti('plan.objetivos.sell')} ${f.formatMoney(Math.abs(fila.ajuste), currency)}`}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </div>
            ) : null}
        </section>
    );
}
