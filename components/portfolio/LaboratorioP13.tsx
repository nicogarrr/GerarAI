'use client';

/**
 * Superficie visible P13 (/portfolio/laboratorio, hub Cartera): gemelo
 * financiero con objetivos persistidos, informe mensual, simulador del
 * pasado, índice personal, radar de fundamentales, detector de
 * expectativas, analista crítico, diario de decisiones (journal del
 * backend + entradas manuales persistidas), historial verificable y
 * búsqueda en la biblioteca. Todo sale de los motores puros de
 * `lib/diferenciadores/` sobre datos reales que pasa el servidor; sin
 * dato se dice «sin datos», nunca se rellena.
 */
import Link from 'next/link';
import { useMemo, useState } from 'react';

import { updateDiferenciadoresSpec } from '@/lib/actions/diferenciadores.actions';
import {
    escenariosGemelo,
    historialDesdeDiario,
    posicionesDesdeHoldings,
} from '@/lib/diferenciadores/adaptadores';
import {
    gemeloFinanciero,
    indicePersonal,
    informeMensual,
    simuladorPasado,
    type MovimientoMes,
    type PuntoSerie,
} from '@/lib/diferenciadores/cartera';
import {
    buscarEnBiblioteca,
    duplicadosBiblioteca,
    radarFundamentales,
    type DocumentoBiblioteca,
    type FundamentalesEmpresa,
} from '@/lib/diferenciadores/empresa';
import {
    serializeDiferenciadoresSpec,
    type EstadoDiferenciadores,
} from '@/lib/diferenciadores/persistencia';
import {
    analistaCritico,
    detectorExpectativas,
    resumenDiario,
    verificarHistorial,
    type EntradaDiario,
    type EntradaExpectativas,
    type TesisParaCritica,
} from '@/lib/diferenciadores/tesis';
import { formatDateNumeric, formatMoney, formatNumber, formatPercent, naFor } from '@/lib/format';
import { useLocale, useT } from '@/lib/i18n/client';

export interface LaboratorioP13Props {
    baseCurrency: string;
    holdings: { symbol: string; value: number | null; currentPrice: number | null }[];
    valorTotal: number;
    movimientos: MovimientoMes[];
    mesActual: string;
    mesAnterior: string;
    hoy: string;
    series: { ticker: string; puntos: PuntoSerie[] }[];
    documentos: DocumentoBiblioteca[];
    documentoTotal: number;
    empresasDisponibles: string[];
    empresa: {
        ticker: string;
        fundamentales: FundamentalesEmpresa;
        expectativas: EntradaExpectativas | null;
        critica: TesisParaCritica | null;
        diarioJournal: EntradaDiario[];
    } | null;
    estadoInicial: EstadoDiferenciadores;
}

const ALERTAS_RADAR: Record<string, string> = {
    ingresos_en_caida: 'portfolio.laboratorio.alertaIngresos',
    margen_operativo_negativo: 'portfolio.laboratorio.alertaMargen',
    deuda_alta: 'portfolio.laboratorio.alertaDeuda',
    beneficio_sin_caja: 'portfolio.laboratorio.alertaCaja',
    dilucion_alta: 'portfolio.laboratorio.alertaDilucion',
};

function Seccion({ titulo, children, nota }: { titulo: string; children: React.ReactNode; nota?: string }) {
    return (
        <section className="w-full min-w-0 rounded-xl border border-gray-800 bg-gray-900/40 p-4 sm:p-5">
            <h2 className="text-lg font-semibold text-gray-100">{titulo}</h2>
            {nota ? <p className="mt-1 text-sm text-gray-400">{nota}</p> : null}
            <div className="mt-4">{children}</div>
        </section>
    );
}

/** dd/mm/aaaa tecleado -> ISO yyyy-mm-dd, o null si no es fecha real. El
 * input nativo type=date se pinta mm/dd/aaaa según el locale del navegador
 * (el atributo lang no lo manda en Chrome), así que el formato visible se
 * fija aquí y solo se persiste ISO. */
function revisionIso(texto: string): string | null {
    const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(texto.trim());
    if (!m) return null;
    const [, dd, mm, yyyy] = m;
    const fecha = new Date(Date.UTC(Number(yyyy), Number(mm) - 1, Number(dd)));
    return fecha.getUTCFullYear() === Number(yyyy) && fecha.getUTCMonth() === Number(mm) - 1 && fecha.getUTCDate() === Number(dd)
        ? `${yyyy}-${mm}-${dd}` : null;
}

function SinDatos({ texto }: { texto: string }) {
    return <p className="text-sm text-gray-400">{texto}</p>;
}

export default function LaboratorioP13(props: LaboratorioP13Props) {
    const t = useT();
    const locale = useLocale();
    // Fecha ISO almacenada -> dd/mm/aaaa en es (nunca mm/dd/yyyy ni ISO crudo
    // de fallback: una fecha inválida es N/D, no el código interno).
    const fechaVisible = (iso: string) => formatDateNumeric(iso, naFor(locale), locale);
    const [estado, setEstado] = useState<EstadoDiferenciadores>(props.estadoInicial);
    const [guardado, setGuardado] = useState<string | null>(null);
    const [aportacion, setAportacion] = useState(300);
    const [cadaDias, setCadaDias] = useState(30);
    const [tickerSimulador, setTickerSimulador] = useState(props.series[0]?.ticker ?? '');
    const [tasa, setTasa] = useState(9);
    const [consulta, setConsulta] = useState('');
    const [nuevoTicker, setNuevoTicker] = useState('');
    const [nuevaAccion, setNuevaAccion] = useState<EntradaDiario['accion']>('comprar');
    const [nuevaConfianza, setNuevaConfianza] = useState(70);
    const [nuevaRevision, setNuevaRevision] = useState('');

    const guardar = async (siguiente: EstadoDiferenciadores) => {
        setEstado(siguiente);
        setGuardado(t('portfolio.laboratorio.saving'));
        const resultado = await updateDiferenciadoresSpec(serializeDiferenciadoresSpec(siguiente));
        setGuardado(resultado.ok ? t('portfolio.laboratorio.saved') : t('portfolio.laboratorio.saveFailed'));
    };

    const posiciones = useMemo(
        () => posicionesDesdeHoldings(props.holdings, estado.objetivos),
        [props.holdings, estado.objetivos],
    );
    const gemelo = useMemo(
        () => gemeloFinanciero(posiciones, escenariosGemelo(posiciones, locale)),
        [posiciones, locale],
    );
    const informeActual = useMemo(
        () => informeMensual(props.mesActual, props.movimientos, null, props.valorTotal),
        [props.mesActual, props.movimientos, props.valorTotal],
    );
    const informeAnterior = useMemo(
        () => informeMensual(props.mesAnterior, props.movimientos, null, null),
        [props.mesAnterior, props.movimientos],
    );
    const serieElegida = props.series.find((s) => s.ticker === tickerSimulador) ?? props.series[0];
    const simulador = useMemo(
        () => (serieElegida ? simuladorPasado(serieElegida.puntos, aportacion, cadaDias) : null),
        [serieElegida, aportacion, cadaDias],
    );
    const indice = useMemo(() => indicePersonal(props.series.map((s) => ({
        ticker: s.ticker,
        peso: posiciones.find((p) => p.ticker === s.ticker)?.valor ?? 0,
        serie: s.puntos,
    }))), [props.series, posiciones]);

    const diarioCompleto = useMemo(
        () => [...(props.empresa?.diarioJournal ?? []), ...estado.diario],
        [props.empresa, estado.diario],
    );
    const resumen = useMemo(() => resumenDiario(diarioCompleto, props.hoy), [diarioCompleto, props.hoy]);
    const historial = useMemo(() => historialDesdeDiario(diarioCompleto), [diarioCompleto]);
    const verificacion = useMemo(() => verificarHistorial(historial), [historial]);

    const radar = props.empresa ? radarFundamentales(props.empresa.fundamentales) : null;
    const expectativas = props.empresa?.expectativas
        ? detectorExpectativas({ ...props.empresa.expectativas, tasaDescuento: tasa / 100 }, locale)
        : null;
    const critica = props.empresa?.critica ? analistaCritico(props.empresa.critica, props.hoy, locale) : null;
    const coincidenciasBiblioteca = useMemo(
        () => (consulta.trim() ? buscarEnBiblioteca(props.documentos, consulta) : []),
        [props.documentos, consulta],
    );
    const resultadosBiblioteca = coincidenciasBiblioteca.slice(0, 10);
    const duplicados = useMemo(() => duplicadosBiblioteca(props.documentos), [props.documentos]);

    const dinero = (v: number) => formatMoney(v, props.baseCurrency, undefined, undefined, locale);
    const pct = (v: number | null) => (v === null ? t('portfolio.laboratorio.sinDatos') : formatPercent(v, undefined, undefined, locale));

    return (
        <div className="flex w-full min-w-0 flex-col gap-4 sm:gap-6">
            {guardado ? <p role="status" className="text-sm text-gray-400">{guardado}</p> : null}

            <Seccion
                titulo={t('portfolio.laboratorio.gemeloTitle')}
                nota={t('portfolio.laboratorio.gemeloNota')}
            >
                {gemelo.estado === 'sin_datos' ? (
                    <SinDatos texto={t('portfolio.laboratorio.gemeloSinDatos')} />
                ) : (
                    <>
                        <div className="-mx-4 overflow-x-auto px-4 [overscroll-behavior-x:contain] sm:mx-0 sm:px-0">
                            <table className="w-full min-w-[34rem] text-sm">
                                <thead>
                                    <tr className="text-left text-gray-400">
                                        <th scope="col" className="py-1 pr-3 font-medium">{t('portfolio.laboratorio.colEmpresa')}</th>
                                        <th scope="col" className="py-1 pr-3 font-medium">{t('portfolio.laboratorio.colValor')}</th>
                                        <th scope="col" className="py-1 pr-3 font-medium">{t('portfolio.laboratorio.colPeso')}</th>
                                        <th scope="col" className="py-1 pr-3 font-medium">{t('portfolio.laboratorio.colObjetivo')}</th>
                                        <th scope="col" className="py-1 font-medium">{t('portfolio.laboratorio.colDesviacion')}</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {posiciones.map((p) => {
                                        const desviacion = gemelo.desviaciones.find((d) => d.ticker === p.ticker);
                                        return (
                                            <tr key={p.ticker} className="border-t border-gray-800 text-gray-200">
                                                <td className="py-2 pr-3 font-medium">{p.ticker}</td>
                                                <td className="py-2 pr-3">{dinero(p.valor)}</td>
                                                <td className="py-2 pr-3">{pct(gemelo.pesos[p.ticker] ?? null)}</td>
                                                <td className="py-2 pr-3">
                                                    <input
                                                        aria-label={t('portfolio.laboratorio.objetivoAria', { ticker: p.ticker })}
                                                        className="min-h-11 w-20 rounded border border-gray-700 bg-gray-900 px-2 py-1 text-base text-gray-100 sm:text-sm"
                                                        inputMode="decimal"
                                                        placeholder="—"
                                                        defaultValue={p.pesoObjetivo !== undefined ? String(Math.round(p.pesoObjetivo * 1000) / 10) : ''}
                                                        onBlur={(e) => {
                                                            const texto = e.target.value.trim().replace(',', '.');
                                                            const objetivos = { ...estado.objetivos };
                                                            if (texto === '') delete objetivos[p.ticker];
                                                            else {
                                                                const numero = Number(texto);
                                                                if (!Number.isFinite(numero) || numero < 0 || numero > 100) return;
                                                                objetivos[p.ticker] = numero / 100;
                                                            }
                                                            void guardar({ ...estado, objetivos });
                                                        }}
                                                    />
                                                </td>
                                                <td className="py-2">{desviacion ? pct(desviacion.desviacion) : '—'}</td>
                                            </tr>
                                        );
                                    })}
                                </tbody>
                            </table>
                        </div>
                        {gemelo.rebalanceo.length > 0 ? (
                            <p className="mt-3 text-sm text-gray-300">
{t('portfolio.laboratorio.rebalanceo', {
                                    operaciones: gemelo.rebalanceo.map((r) => t(
                                        r.importe >= 0 ? 'portfolio.laboratorio.comprarDe' : 'portfolio.laboratorio.venderDe',
                                        { importe: dinero(Math.abs(r.importe)), ticker: r.ticker },
                                    )).join(' · '),
                                })}
                            </p>
                        ) : (
                            <p className="mt-3 text-sm text-gray-400">
                                {t('portfolio.laboratorio.rebalanceoNota')}
                            </p>
                        )}
                        <ul className="mt-4 space-y-2 text-sm text-gray-300">
                            {gemelo.escenarios.map((e) => (
                                <li key={e.nombre} className="flex flex-wrap justify-between gap-2 border-t border-gray-800 pt-2">
                                    <span>{e.nombre}</span>
                                    <span>
                                        {dinero(e.valorAntes)} → {dinero(e.valorDespues)}{' '}
                                        <span className="text-gray-400">({pct(e.valorAntes > 0 ? e.variacion / e.valorAntes : null)})</span>
                                    </span>
                                </li>
                            ))}
                        </ul>
                    </>
                )}
            </Seccion>

            <Seccion
                titulo={t('portfolio.laboratorio.informeTitle')}
                nota={t('portfolio.laboratorio.informeNota')}
            >
                <div className="grid min-w-0 gap-4 sm:grid-cols-2">
                    {[informeActual, informeAnterior].map((informe) => (
                        <div key={informe.mes} className="min-w-0 break-words rounded-lg border border-gray-800 p-3 text-sm text-gray-300 sm:p-4">
                            <p className="font-medium text-gray-100">{informe.mes}</p>
                            {informe.estado === 'sin_datos' ? (
                                <SinDatos texto={t('portfolio.laboratorio.informeSinDatos')} />
                            ) : (
                                <ul className="mt-2 space-y-1">
                                    <li>{t('portfolio.laboratorio.operaciones', { n: informe.operaciones })}</li>
                                    <li>{t('portfolio.laboratorio.masOperada', { ticker: informe.tickerMasActivo ?? '—' })}</li>
                                    <li>{t('portfolio.laboratorio.valorFinal', { valor: informe.valorFinal !== null ? dinero(informe.valorFinal) : t('portfolio.laboratorio.sinDatos') })}</li>
                                    <li>{informe.ganancia !== null ? t('portfolio.laboratorio.ganancia', { valor: dinero(informe.ganancia) }) : t('portfolio.laboratorio.gananciaSinDatos')}</li>
                                </ul>
                            )}
                        </div>
                    ))}
                </div>
            </Seccion>

            <Seccion
                titulo={t('portfolio.laboratorio.simTitle')}
                nota={t('portfolio.laboratorio.simNota')}
            >
                {props.series.length === 0 ? (
                    <SinDatos texto={t('portfolio.laboratorio.simSinDatos')} />
                ) : (
                    <>
                        <div className="flex flex-wrap items-end gap-3 text-sm">
                            <label className="flex min-w-0 flex-1 basis-32 flex-col gap-1 text-gray-400">
                                {t('portfolio.laboratorio.empresa')}
                                <select
                                    className="min-h-11 max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-base text-gray-100 sm:text-sm"
                                    value={serieElegida?.ticker ?? ''}
                                    onChange={(e) => setTickerSimulador(e.target.value)}
                                >
                                    {props.series.map((s) => <option key={s.ticker} value={s.ticker}>{s.ticker}</option>)}
                                </select>
                            </label>
                            <label className="flex min-w-0 flex-1 basis-32 flex-col gap-1 text-gray-400">
                                {t('portfolio.laboratorio.aportacion')}
                                <input
                                    type="number" min={1} value={aportacion}
                                    className="min-h-11 w-full max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-base text-gray-100 sm:w-28 sm:text-sm"
                                    onChange={(e) => setAportacion(Math.max(0, Number(e.target.value) || 0))}
                                />
                            </label>
                            <label className="flex min-w-0 flex-1 basis-32 flex-col gap-1 text-gray-400">
                                {t('portfolio.laboratorio.cada')}
                                <select
                                    className="min-h-11 max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-base text-gray-100 sm:text-sm"
                                    value={cadaDias}
                                    onChange={(e) => setCadaDias(Number(e.target.value))}
                                >
                                    <option value={0}>{t('portfolio.laboratorio.unaVez')}</option>
                                    <option value={30}>{t('portfolio.laboratorio.mes')}</option>
                                    <option value={90}>{t('portfolio.laboratorio.trimestre')}</option>
                                </select>
                            </label>
                        </div>
                        {simulador && simulador.estado === 'ok' ? (
                            <p className="mt-3 text-sm text-gray-300">
{t('portfolio.laboratorio.simResultado', {
                                    aportado: dinero(simulador.aportado),
                                    compras: simulador.compras,
                                    valor: dinero(simulador.valorFinal),
                                    rentabilidad: pct(simulador.rentabilidadTotal),
                                    caida: simulador.maxCaida !== null
                                        ? t('portfolio.laboratorio.simCaida', { caida: pct(simulador.maxCaida) })
                                        : '',
                                })}
                            </p>
                        ) : (
                            <SinDatos texto={t('portfolio.laboratorio.simInsuficiente')} />
                        )}
                        {indice.estado === 'ok' ? (
                            <p className="mt-2 text-sm text-gray-300">
{t('portfolio.laboratorio.indice', {
                                    valor: formatNumber(indice.serie[indice.serie.length - 1].valor, { minimumFractionDigits: 1, maximumFractionDigits: 1 }, undefined, locale),
                                    rentabilidad: pct(indice.rentabilidadTotal),
                                    excluidos: indice.excluidos.length > 0
                                        ? t('portfolio.laboratorio.indiceExcluidos', { tickers: indice.excluidos.join(', ') })
                                        : '',
                                })}
                            </p>
                        ) : null}
                    </>
                )}
            </Seccion>

            <Seccion
                titulo={t('portfolio.laboratorio.empresaTitle')}
                nota={t('portfolio.laboratorio.empresaNota')}
            >
                {props.empresasDisponibles.length > 0 ? (
                    <p className="mb-4 flex flex-wrap gap-2 text-sm">
                        {props.empresasDisponibles.map((ticker) => (
                            <Link
                                key={ticker}
                                href={`/portfolio/laboratorio?empresa=${encodeURIComponent(ticker)}`}
                                className={ticker === props.empresa?.ticker
                                    ? 'inline-flex min-h-11 items-center rounded-full bg-gray-100 px-3 py-1 font-medium text-gray-900'
                                    : 'inline-flex min-h-11 items-center rounded-full border border-gray-700 px-3 py-1 text-gray-300'}
                            >
                                {ticker}
                            </Link>
                        ))}
                    </p>
                ) : null}
                {!props.empresa ? (
                    <SinDatos texto={t('portfolio.laboratorio.empresaSinDatos')} />
                ) : (
                    <div className="grid min-w-0 gap-4 text-sm text-gray-300 md:grid-cols-3">
                        <div className="min-w-0 break-words rounded-lg border border-gray-800 p-3 sm:p-4">
                            <p className="font-medium text-gray-100">{t('portfolio.laboratorio.radarTitle', { ticker: props.empresa.ticker })}</p>
                            {radar && radar.estado === 'ok' ? (
                                <>
                                    <p className="mt-2 text-2xl font-semibold text-gray-100">
                                        {radar.puntuacion !== null ? Math.round(radar.puntuacion) : '—'}
                                        <span className="text-sm font-normal text-gray-400"> {t('portfolio.laboratorio.radarFactores', { n: radar.factoresConDato })}</span>
                                    </p>
                                    {radar.alertas.length > 0 ? (
                                        <ul className="mt-2 list-disc pl-5">
                                            {radar.alertas.map((a) => <li key={a}>{ALERTAS_RADAR[a] ? t(ALERTAS_RADAR[a] as Parameters<typeof t>[0]) : a}</li>)}
                                        </ul>
                                    ) : <p className="mt-2 text-gray-400">{t('portfolio.laboratorio.radarSinAlertas')}</p>}
                                </>
                            ) : (
                                <SinDatos texto={t('portfolio.laboratorio.radarSinDatos', { n: radar?.factoresConDato ?? 0 })} />
                            )}
                        </div>
                        <div className="min-w-0 break-words rounded-lg border border-gray-800 p-3 sm:p-4">
                            <p className="font-medium text-gray-100">{t('portfolio.laboratorio.expectTitle')}</p>
                            {expectativas && expectativas.estado === 'ok' ? (
                                <>
                                    <p className="mt-2">{expectativas.detalle}</p>
                                    <p className="mt-1 text-gray-400">
                                        {t('portfolio.laboratorio.expectVeredicto', { veredicto: expectativas.veredicto })}
                                    </p>
                                    <label className="mt-3 flex items-center gap-2 text-gray-400">
                                        {t('portfolio.laboratorio.tasa')}
                                        <input
                                            type="number" min={4} max={20} step={0.5} value={tasa}
                                            className="min-h-11 w-20 rounded border border-gray-700 bg-gray-900 px-2 py-1 text-base text-gray-100 sm:text-sm"
                                            onChange={(e) => setTasa(Number(e.target.value) || 9)}
                                        />
                                    </label>
                                </>
                            ) : (
                                <SinDatos texto={t('portfolio.laboratorio.expectSinDatos')} />
                            )}
                        </div>
                        <div className="min-w-0 break-words rounded-lg border border-gray-800 p-3 sm:p-4">
                            <p className="font-medium text-gray-100">{t('portfolio.laboratorio.criticoTitle')}</p>
                            {critica && critica.estado === 'ok' ? (
                                <>
                                    <p className="mt-2">
                                        {t('portfolio.laboratorio.completitud', { n: critica.completitud ?? 0 })}
                                        <span className="text-gray-400"> {t('portfolio.laboratorio.completitudNota')}</span>
                                    </p>
                                    {critica.hallazgos.length > 0 ? (
                                        <ul className="mt-2 list-disc pl-5">
                                            {critica.hallazgos.map((h) => (
                                                <li key={h.codigo}>[{h.nivel}] {h.detalle}</li>
                                            ))}
                                        </ul>
                                    ) : <p className="mt-2 text-gray-400">{t('portfolio.laboratorio.criticoSinHuecos')}</p>}
                                </>
                            ) : (
                                <SinDatos texto={t('portfolio.laboratorio.criticoSinDatos')} />
                            )}
                        </div>
                    </div>
                )}
            </Seccion>

            <Seccion
                titulo={t('portfolio.laboratorio.diarioTitle')}
                nota={t('portfolio.laboratorio.diarioNota')}
            >
                {resumen.estado === 'sin_datos' ? (
                    <SinDatos texto={t('portfolio.laboratorio.diarioSinDatos')} />
                ) : (
                    <ul className="space-y-1 text-sm text-gray-300">
                        <li>{t('portfolio.laboratorio.diarioResumen', {
                            total: resumen.total,
                            revisadas: resumen.revisadas,
                            acierto: resumen.tasaAcierto !== null
                                ? t('portfolio.laboratorio.diarioAcierto', { pct: pct(resumen.tasaAcierto) })
                                : '',
                        })}</li>
                        <li>{t('portfolio.laboratorio.revisionesVencidas', { n: resumen.revisionesVencidas.length })}</li>
                        <li>{verificacion.valido
                            ? t('portfolio.laboratorio.historialOk', {
                                n: verificacion.total,
                                sello: historial.length > 0
                                    ? t('portfolio.laboratorio.historialSello', { hash: historial[historial.length - 1].hash.slice(0, 12) })
                                    : '',
                            })
                            : t('portfolio.laboratorio.historialRoto', { n: verificacion.primerFallo ?? 0 })}</li>
                    </ul>
                )}
                {diarioCompleto.length > 0 ? (
                    <ul className="mt-3 space-y-1 text-sm text-gray-300">
                        {diarioCompleto.slice(-8).map((e) => (
                            <li key={e.id} className="flex flex-wrap items-center gap-2">
                                <span>{fechaVisible(e.fecha)} · {e.ticker} · {t(`portfolio.laboratorio.${e.accion}` as Parameters<typeof t>[0])}
                                    {e.revisarEl ? <>{' · '}{t('portfolio.laboratorio.revisarEl', { fecha: fechaVisible(e.revisarEl) })}</> : ''}
                                    {e.acierto !== undefined ? <>{' · '}{t(e.acierto ? 'portfolio.laboratorio.acerto' : 'portfolio.laboratorio.noAcerto')}</> : ''}</span>
                                {e.id.startsWith('manual-') && e.acierto === undefined ? (
                                    <>
                                        <button
                                            type="button"
                                            className="inline-flex min-h-11 min-w-11 items-center justify-center rounded border border-gray-700 px-3 py-0.5 text-gray-200"
                                            onClick={() => void guardar({
                                                ...estado,
                                                diario: estado.diario.map((d) => d.id === e.id ? { ...d, acierto: true } : d),
                                            })}
                                        >{t('portfolio.laboratorio.acerto')}</button>
                                        <button
                                            type="button"
                                            className="inline-flex min-h-11 min-w-11 items-center justify-center rounded border border-gray-700 px-3 py-0.5 text-gray-200"
                                            onClick={() => void guardar({
                                                ...estado,
                                                diario: estado.diario.map((d) => d.id === e.id ? { ...d, acierto: false } : d),
                                            })}
                                        >{t('portfolio.laboratorio.noAcerto')}</button>
                                    </>
                                ) : null}
                            </li>
                        ))}
                    </ul>
                ) : null}
                <form
                    className="mt-4 flex flex-wrap items-end gap-3 text-sm"
                    onSubmit={(ev) => {
                        ev.preventDefault();
                        const ticker = nuevoTicker.trim().toUpperCase();
                        if (!/^[A-Z0-9][A-Z0-9.^-]{0,23}$/.test(ticker)) return;
                        const entrada: EntradaDiario = {
                            id: `manual-${Date.now()}`,
                            ticker,
                            fecha: props.hoy,
                            accion: nuevaAccion,
                            confianza: Math.min(100, Math.max(0, nuevaConfianza)) / 100,
                            ...(revisionIso(nuevaRevision) ? { revisarEl: revisionIso(nuevaRevision)! } : {}),
                        };
                        void guardar({ ...estado, diario: [...estado.diario, entrada].slice(-60) });
                        setNuevoTicker('');
                        setNuevaRevision('');
                    }}
                >
                    <label className="flex min-w-0 flex-1 basis-32 flex-col gap-1 text-gray-400">
                        {t('portfolio.laboratorio.empresa')}
                        <input
                            value={nuevoTicker} onChange={(e) => setNuevoTicker(e.target.value)}
                            placeholder="MSFT" required
                            className="min-h-11 w-full max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-base uppercase text-gray-100 sm:w-28 sm:text-sm"
                        />
                    </label>
                    <label className="flex min-w-0 flex-1 basis-32 flex-col gap-1 text-gray-400">
                        {t('portfolio.laboratorio.decision')}
                        <select
                            value={nuevaAccion}
                            onChange={(e) => setNuevaAccion(e.target.value as EntradaDiario['accion'])}
                            className="min-h-11 max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-base text-gray-100 sm:text-sm"
                        >
                            <option value="comprar">{t('portfolio.laboratorio.comprar')}</option>
                            <option value="vender">{t('portfolio.laboratorio.vender')}</option>
                            <option value="mantener">{t('portfolio.laboratorio.mantener')}</option>
                            <option value="descartar">{t('portfolio.laboratorio.descartar')}</option>
                        </select>
                    </label>
                    <label className="flex min-w-0 flex-1 basis-32 flex-col gap-1 text-gray-400">
                        {t('portfolio.laboratorio.confianza')}
                        <input
                            type="number" min={0} max={100} value={nuevaConfianza}
                            onChange={(e) => setNuevaConfianza(Number(e.target.value) || 0)}
                            className="min-h-11 w-full max-w-full rounded sm:w-24 border border-gray-700 bg-gray-900 px-2 py-1 text-base text-gray-100 sm:text-sm"
                        />
                    </label>
                    <label className="flex min-w-0 flex-1 basis-32 flex-col gap-1 text-gray-400">
                        {t('portfolio.laboratorio.revisarElLabel')}
                        <input
                            type="text" inputMode="numeric" placeholder="dd/mm/aaaa"
                            pattern="\d{2}/\d{2}/\d{4}" value={nuevaRevision}
                            aria-invalid={nuevaRevision !== '' && revisionIso(nuevaRevision) === null}
                            onChange={(e) => setNuevaRevision(e.target.value)}
                            className="min-h-11 w-full max-w-full rounded sm:w-32 border border-gray-700 bg-gray-900 px-2 py-1 text-base text-gray-100 sm:text-sm"
                        />
                    </label>
                    <button type="submit" className="inline-flex min-h-11 min-w-11 flex-1 basis-32 items-center justify-center rounded bg-gray-100 px-4 py-1.5 font-medium text-gray-900 sm:flex-none">
                        {t('portfolio.laboratorio.anotar')}
                    </button>
                </form>
            </Seccion>

            <Seccion
                titulo={t('portfolio.laboratorio.biblioTitle')}
                nota={t('portfolio.laboratorio.biblioNota', { cargados: props.documentos.length, total: props.documentoTotal })}
            >
                <input
                    aria-label={t('portfolio.laboratorio.biblioBuscar')}
                    value={consulta}
                    onChange={(e) => setConsulta(e.target.value)}
                    placeholder={t('portfolio.laboratorio.biblioPlaceholder')}
                    className="min-h-11 w-full max-w-md rounded border border-gray-700 bg-gray-900 px-3 py-2 text-base text-gray-100 sm:text-sm"
                />
                {consulta.trim() ? (
                    resultadosBiblioteca.length > 0 ? (
                        <>
                            <ul className="mt-3 space-y-1 text-sm text-gray-300">
                                {resultadosBiblioteca.map((r) => <li key={r.id}>{r.titulo}</li>)}
                            </ul>
                            {coincidenciasBiblioteca.length > resultadosBiblioteca.length ? (
                                <p className="mt-2 text-sm text-gray-400">
                                    {t('portfolio.laboratorio.biblioMostrando', { mostrados: resultadosBiblioteca.length, total: coincidenciasBiblioteca.length })}
                                </p>
                            ) : null}
                        </>
                    ) : <p className="mt-3 text-sm text-gray-400">{t('portfolio.laboratorio.biblioSinResultados')}</p>
                ) : null}
                <p className="mt-3 text-sm text-gray-400">
{duplicados.length > 0
                        ? t('portfolio.laboratorio.biblioDuplicados', { n: duplicados.length })
                        : t('portfolio.laboratorio.biblioSinDuplicados')}{' '}
                    <Link href="/knowledge" className="inline-flex min-h-11 min-w-11 items-center text-gray-200 underline">{t('portfolio.laboratorio.biblioAbrir')}</Link>
                </p>
            </Seccion>
        </div>
    );
}
