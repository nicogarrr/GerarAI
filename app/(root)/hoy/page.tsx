import { Suspense } from 'react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { isHoyPulsoEnabled } from '@/lib/config/hoy-resumenes';
import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';
import { conPlazo, RESUMENES_PULSO_PLAZO_MS } from '@/lib/market/resumenes-sesion';
import { pulsoHoy, textoBases } from '@/lib/market/pulso-hoy';
import { LIVE_QUOTE_INSTRUMENT_KEYS } from '@/lib/market/live-quote-instrument-keys.generated';
import { changeToneClass } from '@/lib/format';
import { PageHeader } from '@/components/ui/page-header';
import type { LiveQuote } from '@/lib/market/live-quotes';
import { getTickerContext } from '@/lib/actions/ticker-context.actions';
import NewsSection from '@/components/NewsSection';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('markets.hoy.metaTitle', 'markets.hoy.metaDescription');
}

function FilaExtremo({ quote, nombre, pct }: { quote: LiveQuote; nombre: string; pct: string }) {
    return (
        <li className="flex items-baseline justify-between gap-3 py-1.5">
            <span className="min-w-0 truncate text-sm text-gray-200">{nombre}</span>
            <span className={`shrink-0 text-sm font-medium tabular-nums ${changeToneClass(quote.changePercent)}`}>
                {pct}
            </span>
        </li>
    );
}

/**
 * Noticias de tu cartera y watchlist en «Hoy» (auditoría 2026-12-18:
 * Hoy solo enseñaba índices, sin conexión con lo que el usuario tiene
 * o sigue). Reusa los datos existentes: getTickerContext (cartera +
 * watchlist, con disponibilidad honesta) y NewsSection (la misma
 * sección de Inicio, con su dedupe). Sin tickers no se finge una lista
 * personal con noticias generales; si la lectura falló se dice, no se
 * presenta como «no sigues empresas».
 */
async function NoticiasSeguimiento({ t }: { t: Awaited<ReturnType<typeof getT>> }) {
    const context = await getTickerContext().catch(() => ({
        portfolioTickers: [] as string[],
        watchlistTickers: [] as string[],
        availability: { portfolio: false, watchlist: false },
    }));
    const symbols = [...new Set([...context.portfolioTickers, ...context.watchlistTickers])];
    if (symbols.length === 0) {
        const fallo = !context.availability.portfolio && !context.availability.watchlist;
        return (
            <section className="mt-4 rounded-xl border border-gray-800 bg-surface-1 p-4">
                <h2 className="text-sm font-semibold text-gray-200">{t('markets.hoy.seguimientoTitulo')}</h2>
                <p className="mt-1 text-sm leading-relaxed text-gray-400">
                    {t(fallo ? 'markets.hoy.seguimientoNoDisponible' : 'markets.hoy.seguimientoVacio')}
                </p>
            </section>
        );
    }
    return (
        <div className="mt-4">
            <NewsSection symbols={symbols} />
        </div>
    );
}

/**
 * Pantalla «Hoy»: pulso agregado de los índices que /mercados ya
 * cotiza (misma acción y misma caché; ninguna petición extra al
 * proveedor). Encendida por defecto y enlazada en el hub Mercados;
 * apagado de emergencia con `PULSO_HOY_ENABLED=0`.
 */
export default async function HoyPage() {
    if (!isHoyPulsoEnabled()) notFound();
    const [t, fmt, lectura] = await Promise.all([
        getT(),
        getFormat(),
        // Carga fría acotada con el mismo plazo que /resumenes: en caliente la
        // caché fechada responde al instante; en frío no se espera a las ~40
        // cotizaciones. Vencido el plazo o en fallo, la página declara el error
        // con reintento manual — un fallo nunca se presenta como «sin datos»
        // legítimo (IAW-09). La petición sigue en segundo plano poblando la
        // caché, así que reintentar ya encuentra la foto buena.
        conPlazo(
            getLiveMarketGroup('indice').then(
                (snapshot) => ({ fallo: false as const, snapshot }),
                () => ({ fallo: true as const, snapshot: null }),
            ),
            RESUMENES_PULSO_PLAZO_MS,
            { fallo: true as const, snapshot: null },
        ),
    ]);
    const pulso = pulsoHoy(lectura.snapshot?.groups[0]?.quotes ?? []);
    const pct = (value: number | null) =>
        fmt.formatPercent(value, { fromRatio: false, digits: 2, signDisplay: 'always' });
    const nombre = (quote: LiveQuote) => t(LIVE_QUOTE_INSTRUMENT_KEYS[quote.nameKey]);

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
            <PageHeader title={t('markets.hoy.metaTitle')} description={t('markets.hoy.description')} />
            {lectura.fallo ? (
                <div className="mt-6">
                    <p className="text-sm leading-relaxed text-gray-400">{t('markets.hoy.errorCarga')}</p>
                    {/* Reintento manual acotado: la carga sigue en segundo
                        plano y esta recarga ya lee la caché fechada; sin
                        bucle automático. */}
                    <Link
                        href="/hoy"
                        className="mt-1 inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                    >
                        {t('common.actions.retry')}
                    </Link>
                </div>
            ) : pulso.tono === 'sin_datos' ? (
                <p className="mt-6 text-sm leading-relaxed text-gray-400">{t('markets.hoy.sinDatos')}</p>
            ) : (
                <>
                    <section aria-label={t('markets.hoy.metaTitle')} className="mt-6 rounded-xl border border-gray-800 bg-surface-1 p-4">
                        <p className="text-lg font-semibold text-gray-100">{t(`markets.hoy.tono.${pulso.tono}`)}</p>
                        <p className="mt-1 text-sm leading-relaxed text-gray-300">
                            {t('markets.hoy.sesion', { date: fmt.formatMarketDate(pulso.fechaSesion) })}
                            {' · '}{textoBases(pulso, t, fmt.formatMarketDate)}
                        </p>
                        <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-5">
                            <div>
                                <dt className="text-sm text-gray-400">{t('markets.hoy.amplitud')}</dt>
                                <dd className="mt-1 text-xl font-semibold tabular-nums text-gray-100">
                                    {fmt.formatPercent(pulso.amplitud, { digits: 0 })}
                                </dd>
                                <dd className="text-sm text-gray-400">
                                    {t('markets.hoy.amplitudDetalle', { suben: pulso.suben, medidos: pulso.medidos })}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-sm text-gray-400">{t('markets.hoy.mediana')}</dt>
                                <dd className={`mt-1 text-xl font-semibold tabular-nums ${changeToneClass(pulso.medianaPct)}`}>
                                    {pct(pulso.medianaPct)}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-sm text-gray-400">{t('markets.hoy.suben')}</dt>
                                <dd className="mt-1 text-xl font-semibold tabular-nums text-good">{pulso.suben}</dd>
                            </div>
                            <div>
                                <dt className="text-sm text-gray-400">{t('markets.hoy.bajan')}</dt>
                                <dd className="mt-1 text-xl font-semibold tabular-nums text-bad">{pulso.bajan}</dd>
                            </div>
                            {/* Sin cambio a la vista: suben + bajan no
                                sumaban los medidos y el hueco parecía un
                                error de conteo (en Resúmenes ya se dice). */}
                            <div>
                                <dt className="text-sm text-gray-400">{t('markets.hoy.planos')}</dt>
                                <dd className="mt-1 text-xl font-semibold tabular-nums text-gray-100">{pulso.planos}</dd>
                            </div>
                        </dl>
                        {/* Conteos que suman: suben + bajan + sin cambio =
                            medidos. Sin los planos, 16 + 22 frente a 39
                            medidos dejaba un índice sin explicar. */}
                        <p className="mt-3 text-sm tabular-nums text-gray-400">
                            {t('markets.hoy.planosDetalle', {
                                suben: pulso.suben, bajan: pulso.bajan,
                                planos: pulso.planos, medidos: pulso.medidos,
                            })}
                        </p>
                        {pulso.excluidosOtraSesion > 0 || pulso.actualizadoEn !== null ? (
                            <p className="mt-4 text-sm text-gray-400">
                                {pulso.excluidosOtraSesion > 0
                                    ? <>{t('markets.hoy.otraSesion', { count: pulso.excluidosOtraSesion })}. </>
                                    : null}
                                {pulso.actualizadoEn !== null
                                    ? t('markets.hoy.actualizado', {
                                        time: fmt.formatUserDateTime(pulso.actualizadoEn * 1000, {
                                            day: 'numeric',
                                            month: 'short',
                                            year: 'numeric',
                                            hour: '2-digit',
                                            minute: '2-digit',
                                        }),
                                    })
                                    : null}
                            </p>
                        ) : null}
                        <p className="mt-1 text-sm text-gray-400">{t('markets.hoy.fuente')}</p>
                    </section>
                    <div className="mt-4 grid gap-4 sm:grid-cols-2">
                        {pulso.lideres.length ? (
                            <section aria-label={t('markets.hoy.lideres')} className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                                <h2 className="text-sm font-semibold text-gray-200">{t('markets.hoy.lideres')}</h2>
                                <ul className="mt-2 divide-y divide-gray-800/60">
                                    {pulso.lideres.map((quote) => (
                                        <FilaExtremo key={quote.symbol} quote={quote} nombre={nombre(quote)} pct={pct(quote.changePercent)} />
                                    ))}
                                </ul>
                            </section>
                        ) : null}
                        {pulso.rezagados.length ? (
                            <section aria-label={t('markets.hoy.rezagados')} className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                                <h2 className="text-sm font-semibold text-gray-200">{t('markets.hoy.rezagados')}</h2>
                                <ul className="mt-2 divide-y divide-gray-800/60">
                                    {pulso.rezagados.map((quote) => (
                                        <FilaExtremo key={quote.symbol} quote={quote} nombre={nombre(quote)} pct={pct(quote.changePercent)} />
                                    ))}
                                </ul>
                            </section>
                        ) : null}
                    </div>
                    {pulso.vix ? (
                        <section aria-label={t('markets.hoy.volatilidad')} className="mt-4 rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <div className="flex items-baseline justify-between gap-3">
                                <h2 className="text-sm font-semibold text-gray-200">{t('markets.hoy.volatilidad')} <span className="font-normal text-gray-400">· {t('markets.hoy.vixRiesgo')}</span></h2>
                                <p className="text-sm tabular-nums text-gray-200">
                                    {fmt.formatNumber(pulso.vix.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                                    {' · '}
                                    {/* VIX en positivo = más volatilidad: tono de riesgo, no verde. */}
                                    <span className={changeToneClass(pulso.vix.changePercent, true)}>{pct(pulso.vix.changePercent)}</span>
                                    {pulso.vix.changeReferenceDate ? (
                                        <span className="block text-sm text-gray-400">
                                            {t('markets.live.changeBase', { date: fmt.formatMarketDate(pulso.vix.changeReferenceDate) })}
                                        </span>
                                    ) : null}
                                </p>
                            </div>
                        </section>
                    ) : null}
                </>
            )}
            <Suspense fallback={null}>
                <NoticiasSeguimiento t={t} />
            </Suspense>
            <p className="mt-6">
                <Link href="/mercados" className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200">
                    {t('markets.hoy.verMercados')}
                </Link>
            </p>
        </main>
    );
}
