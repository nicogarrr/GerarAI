import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { isResumenesSesionEnabled } from '@/lib/config/hoy-resumenes';
import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';
import { pulsoHoy, textoBases } from '@/lib/market/pulso-hoy';
import {
    RESUMENES_DISPONIBILIDAD_PLAZO_MS,
    RESUMENES_HORARIO,
    RESUMENES_PULSO_PLAZO_MS,
    conPlazo,
    resumenMomento,
} from '@/lib/market/resumenes-sesion';
import { changeToneClass } from '@/lib/format';
import { PageHeader } from '@/components/ui/page-header';
import { ResumenIA } from '@/components/markets/ResumenIA';
import { getAiAvailability } from '@/lib/actions/ai-availability.actions';
import { LIVE_QUOTE_INSTRUMENT_KEYS } from '@/lib/market/live-quote-instrument-keys.generated';
import { cookies } from 'next/headers';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { EXPERIENCE_MODE_COOKIE, resolveExperienceMode } from '@/lib/ui/experience-mode';
import { resumenNivel } from '@/lib/market/mercado-lectura';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('markets.resumenes.metaTitle', 'markets.resumenes.metaDescription');
}

/**
 * Resúmenes de sesión (antes de la apertura, mediodía, cierre y
 * semanal): horario en hora de Madrid, resumen de datos determinista
 * desde el pulso de índices y redacción IA opcional a petición.
 * Encendida por defecto y enlazada en el hub Mercados; apagado de
 * emergencia con `RESUMENES_SESION_ENABLED=0`.
 */
export default async function ResumenesPage() {
    if (!isResumenesSesionEnabled()) notFound();
    const [t, fmt, snapshot, disponibilidad] = await Promise.all([
        getT(),
        getFormat(),
        // Carga fría acotada: en caliente la caché fechada responde al
        // instante; en frío no se espera a las ~40 cotizaciones (peor
        // caso ~56 s). Vencido el plazo, vacío honesto con reintento y
        // la carga sigue en segundo plano poblando la caché, así que
        // reintentar ya encuentra la foto buena.
        conPlazo(getLiveMarketGroup('indice'), RESUMENES_PULSO_PLAZO_MS, null),
        // Sonda sin gasto de cuota: si la IA está degradada/en pausa se
        // declara al entrar, no tras pulsar «generar». Si la sonda
        // falla o vence su plazo (null) no se afirma nada y el botón
        // sigue disponible; nunca bloquea la página.
        conPlazo(getAiAvailability('analysis'), RESUMENES_DISPONIBILIDAD_PLAZO_MS, null),
    ]);
    const pausaInicial = disponibilidad && !disponibilidad.can_start
        ? { resetsAt: disponibilidad.resets_at }
        : null;
    const pulso = pulsoHoy(snapshot?.groups[0]?.quotes ?? []);
    const fotoEnMs = pulso.actualizadoEn !== null ? pulso.actualizadoEn * 1000 : snapshot?.fetchedAt ?? null;
    const momento = resumenMomento(new Date());
    const vigente = momento.vigente ?? 'preapertura';
    // Nivel de detalle: mismo dato, distinta densidad. Simple lee el
    // llano y pliega el detalle; Experto ve el as-of completo.
    const [usuario, cookieStore] = await Promise.all([
        requireAuthenticatedUser().catch(() => null),
        cookies(),
    ]);
    const nivel = resumenNivel(resolveExperienceMode(
        usuario?.experienceMode,
        cookieStore.get(EXPERIENCE_MODE_COOKIE)?.value,
    ));

    const detalleDatos = pulso.tono === 'sin_datos' ? null : (
        <div className="mt-3 space-y-1.5 text-sm leading-relaxed text-gray-200">
            <p>
                {t(`markets.hoy.tono.${pulso.tono}`)}
                {' · '}
                {t('markets.hoy.amplitudDetalle', { suben: pulso.suben, medidos: pulso.medidos })}
                {' · '}
                {t('markets.hoy.mediana')}{' '}
                <span className={`font-medium tabular-nums ${changeToneClass(pulso.medianaPct)}`}>
                    {fmt.formatPercent(pulso.medianaPct, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                </span>
            </p>
            {nivel.counts ? (
            <p className="text-gray-300">
                {t('markets.hoy.suben')}: <span className="font-medium tabular-nums text-good">{pulso.suben}</span>
                {' · '}
                {t('markets.hoy.bajan')}: <span className="font-medium tabular-nums text-bad">{pulso.bajan}</span>
                {' · '}
                {/* Planos y medidos a la vista (auditoría 9fb0e4cc):
                    16 + 22 frente a 39 medidos dejaba un índice
                    sin explicar. Suben + bajan + sin cambio =
                    medidos, siempre. */}
                {t('markets.hoy.planos')}: <span className="font-medium tabular-nums">{pulso.planos}</span>
                {' · '}
                {t('markets.hoy.medidos')}: <span className="font-medium tabular-nums">{pulso.medidos}</span>
                {' · '}
                {t('markets.hoy.amplitud')}: <span className="tabular-nums">{fmt.formatPercent(pulso.amplitud, { digits: 0 })}</span>
            </p>
            ) : null}
            {pulso.lideres.length ? (
                <p className="text-gray-300">
                    {t('markets.hoy.lideres')}:{' '}
                    {pulso.lideres.map((quote, index) => (
                        <span key={quote.symbol} className="tabular-nums">
                            {t(LIVE_QUOTE_INSTRUMENT_KEYS[quote.nameKey])}{' '}
                            <span className={changeToneClass(quote.changePercent)}>
                                {fmt.formatPercent(quote.changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                            </span>{index < pulso.lideres.length - 1 ? ' · ' : ''}
                        </span>
                    ))}
                </p>
            ) : null}
            {pulso.rezagados.length ? (
                <p className="text-gray-300">
                    {t('markets.hoy.rezagados')}:{' '}
                    {pulso.rezagados.map((quote, index) => (
                        <span key={quote.symbol} className="tabular-nums">
                            {t(LIVE_QUOTE_INSTRUMENT_KEYS[quote.nameKey])}{' '}
                            <span className={changeToneClass(quote.changePercent)}>
                                {fmt.formatPercent(quote.changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                            </span>{index < pulso.rezagados.length - 1 ? ' · ' : ''}
                        </span>
                    ))}
                </p>
            ) : null}
            {pulso.vix ? (
                <p className="text-gray-300">
                    {t('markets.hoy.volatilidad')}:{' '}
                    <span className="tabular-nums">
                        {fmt.formatNumber(pulso.vix.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}{' '}
                        <span className={changeToneClass(pulso.vix.changePercent, true)}>
                            {fmt.formatPercent(pulso.vix.changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                        </span>
                        {pulso.vix.changeReferenceDate
                            ? <> {t('markets.live.changeBase', { date: fmt.formatMarketDate(pulso.vix.changeReferenceDate) })}</>
                            : null}
                    </span>
                </p>
            ) : null}
            {/* Fecha siempre a la vista, también con foto stale
                de caché: hora del proveedor si la hay; si no,
                cuándo se tomó la foto (fetchedAt). */}
            {fotoEnMs !== null ? (
                <p className="text-gray-400">
                    {nivel.fullAsOf && pulso.excluidosOtraSesion > 0
                        ? <>{t('markets.resumenes.otraSesion', { count: pulso.excluidosOtraSesion })} · </>
                        : null}
                    {t('markets.hoy.actualizado', {
                        time: fmt.formatUserDateTime(fotoEnMs),
                    })}
                </p>
            ) : null}
        </div>
    );

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
            <PageHeader
                title={t('markets.resumenes.metaTitle')}
                description={t('markets.resumenes.description')}
            />
            <p className="mt-4 text-sm text-gray-400">
                {t(momento.siguienteEnDias === 1 ? 'markets.resumenes.siguienteManana' : 'markets.resumenes.siguiente', {
                    slot: t(`markets.resumenes.slots.${momento.siguiente}.nombre`),
                    hora: momento.siguienteHora,
                })}
            </p>
            <ul className="mt-4 grid gap-3 sm:grid-cols-2">
                {RESUMENES_HORARIO.map((horario) => (
                    <li
                        key={horario.slot}
                        className={`rounded-xl border bg-surface-1 p-4 ${horario.slot === vigente ? 'border-teal-400/50' : 'border-gray-800'}`}
                    >
                        <div className="flex items-baseline justify-between gap-3">
                            <h2 className="text-sm font-semibold text-gray-100">
                                {t(`markets.resumenes.slots.${horario.slot}.nombre`)}
                            </h2>
                            <span className="shrink-0 text-sm tabular-nums text-gray-300">{horario.hora}</span>
                        </div>
                        <p className="mt-1 text-sm text-gray-400">
                            {t(horario.slot === 'semanal' ? 'markets.resumenes.domingo' : 'markets.resumenes.diasLaborables')}
                        </p>
                        <p className="mt-2 text-sm leading-relaxed text-gray-300">
                            {t(`markets.resumenes.slots.${horario.slot}.detalle`)}
                        </p>
                        {horario.slot === vigente ? (
                            <p className="mt-2 text-sm font-medium text-teal-300">{t('markets.resumenes.vigente')}</p>
                        ) : null}
                    </li>
                ))}
            </ul>
            <section aria-label={t('markets.resumenes.datosTitulo')} className="mt-4 rounded-xl border border-gray-800 bg-surface-1 p-4">
                <h2 className="text-sm font-semibold text-gray-200">{t('markets.resumenes.datosTitulo')}</h2>
                {pulso.tono === 'sin_datos' ? (
                    <div className="mt-3">
                        <p className="text-sm leading-relaxed text-gray-400">{t('markets.hoy.sinDatos')}</p>
                        {/* Reintento manual acotado: si la carga fría venció
                            su plazo, sigue en segundo plano y esta recarga
                            ya lee la caché fechada; sin bucle automático. */}
                        <Link
                            href="/resumenes"
                            className="mt-1 inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                        >
                            {t('common.actions.retry')}
                        </Link>
                    </div>
                ) : (
                    <>
                        <p className="mt-2 text-sm leading-relaxed text-gray-300">
                            {t('markets.resumenes.sesion', { date: fmt.formatMarketDate(pulso.fechaSesion) })}
                            {' · '}{textoBases(pulso, t, fmt.formatMarketDate)}
                        </p>
                        {nivel.plain ? (
                            <p className="mt-3 text-base leading-relaxed text-gray-200">
                                {t('markets.resumenes.llano', {
                                    tono: t(`markets.hoy.tono.${pulso.tono}`),
                                    suben: pulso.suben,
                                    medidos: pulso.medidos,
                                    mediana: fmt.formatPercent(pulso.medianaPct, { fromRatio: false, digits: 2, signDisplay: 'always' }),
                                })}
                            </p>
                        ) : null}
                        {nivel.detailOpen ? detalleDatos : (
                            <details className="mt-2">
                                <summary className="flex min-h-12 cursor-pointer list-none items-center text-base font-medium text-teal-300 [&::-webkit-details-marker]:hidden">
                                    {t('markets.resumenes.verDetalle')}
                                </summary>
                                {detalleDatos}
                            </details>
                        )}
                    </>
                )}
            </section>
            <ResumenIA slot={vigente} pausaInicial={pausaInicial} />
            <p className="mt-6">
                <Link href="/hoy" className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200">
                    {t('markets.resumenes.verHoy')}
                </Link>
            </p>
        </main>
    );
}
