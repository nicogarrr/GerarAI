import Link from 'next/link';
import { ChevronRight } from 'lucide-react';

import type { AnalystTargets } from '@/lib/research/analyst-targets';
import type { KeyStats } from '@/lib/research/key-stats';
import type { ResearchLongTermModel, MoatScoreMetric } from '@/lib/actions/research.actions';
import type { ShareCapital } from '@/lib/actions/share-capital.actions';
import type { ManagementCredibility } from '@/components/research/sections/ManagementCredibilitySection';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { sameTargetUnit } from '@/lib/analyst-target-currency';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import { FairValueCard } from '@/components/research/FairValueCard';
import { getCanonicalFairValue } from '@/lib/research/fair-value';
import type { ResearchTtm } from '@/lib/research/ttm-display';
import { modelIsPublishable } from '@/lib/research/coverage-state';
import { canonical52WeekRange, canonicalAnalystTarget, canonicalEpsTtm, canonicalEpsTtmPeriodEnd, canonicalEpsTtmProvenance, canonicalPayout, canonicalPer, adrBasis } from '@/lib/research/canonical-metrics';
import { ttmProvenanceLabel } from '@/lib/research/ttm-display';
import { dividendYieldReading } from '@/lib/research/canonical-dividend';
import { plausibleUpsidePct } from '@/lib/research/valuation-summary';
import { GlossaryTerm } from '@/components/GlossaryTerm';

const GRADE_KEYS = {
  high: 'research.credibility.grade.high',
  mixed: 'research.credibility.grade.mixed',
  low: 'research.credibility.grade.low',
  insufficient_history: 'research.credibility.grade.insufficientHistory',
} as const;

// flex-wrap + ml-auto en el valor: cuando etiqueta y valor no caben en una
// línea (p.ej. «Compromisos de la directiva» frente a «N/D · historial
// insuficiente», 150px + 224px en una fila de ~309px a 375px), el valor cae a
// su propia línea alineado a la derecha y la etiqueta deja de comprimirse a
// ~73px hasta desbordar su caja (medido en prod, 3 dic 2026). Las filas que
// sí caben quedan en una línea como antes.
// `explain`: que significa la cifra en lenguaje llano (auditoria visual
// 2026-12-12), linea propia bajo la nota; el glosario de la etiqueta
// (8354) explica el termino al tocarlo. Union de ambas en ronda 13.
function Row({ href, label, value, note, ariaLabel, explain }: { href?: string; label: React.ReactNode; value: string; note?: string; ariaLabel?: string; explain?: string }) {
  const labelBlock = (
    <span className="min-w-0">
      <span className="block text-sm font-medium text-gray-300">{label}</span>
      {note ? <span className="mt-0.5 block text-sm leading-5 text-gray-400">{note}</span> : null}
      {explain ? <span className="mt-0.5 block text-sm leading-5 text-gray-400">{explain}</span> : null}
    </span>
  );
  if (!href) {
    // Dato de mercado sin sección propia en la ficha: fila informativa, sin enlace.
    return (
      <li className="flex min-h-[44px] flex-wrap items-center justify-between gap-3 border-b border-gray-800/70 py-2 last:border-0">
        {labelBlock}
        <span className="ml-auto shrink-0 text-base font-semibold tabular-nums text-gray-50">{value}</span>
      </li>
    );
  }
  // Enlace estirado (after:inset-0) en vez de envolver la fila: la etiqueta
  // puede llevar un GlossaryTerm enfocable sin anidar interactivos dentro
  // del <a>. La etiqueta va sobre el enlace pero sin capturar clics, salvo
  // el disparador del glosario ([tabindex]), que sí los recibe.
  return (
    <li className="group relative flex min-h-[44px] flex-wrap items-center justify-between gap-3 border-b border-gray-800/70 py-2 last:border-0">
      <span className="pointer-events-none relative z-10 min-w-0 [&_[tabindex]]:pointer-events-auto">{labelBlock}</span>
      <Link
        aria-label={`${ariaLabel ?? (typeof label === 'string' ? label : '')}: ${value}`}
        className="ml-auto flex shrink-0 items-center gap-1 text-base font-semibold tabular-nums text-gray-50 after:absolute after:inset-0 after:content-[''] group-hover:text-teal-200"
        href={href}
        scroll={false}
      >
        {value}
        <ChevronRight aria-hidden="true" className="h-3.5 w-3.5 text-gray-600 group-hover:text-teal-300" />
      </Link>
    </li>
  );
}

/**
 * Panel de vistazo rápido del Resumen (estilo Investing, decisión de Nico
 * del 29-oct-2026): solo datos reales y verificables que ya existen en la
 * ficha, cada fila enlazada a su sección. Sin veredicto técnico tipo
 * «venta fuerte» (descartado explícitamente). Una fila sin dato real no se
 * pinta: nada de relleno.
 */
export async function QuickGlancePanel({ ticker, currency, model, analysts, livePrice, liveCurrency, priceObservation, ttm, shareCapital, credibility, moatScore, keyStats = null }: {
  ticker: string;
  currency: string | null | undefined;
  model: ResearchLongTermModel | null;
  analysts: AnalystTargets | null;
  livePrice: number | null;
  liveCurrency?: string | null;
  priceObservation?: string | null;
  ttm?: ResearchTtm | null;
  shareCapital: ShareCapital | null;
  credibility: ManagementCredibility | null;
  moatScore: MoatScoreMetric | null;
  keyStats?: KeyStats | null;
}) {
  // Cifras y fechas con el idioma activo: con los formateadores sueltos de
  // lib/format la ficha en inglés salía «+87,2 %», «630,00 US$», «19 nov 2026».
  const [t, locale, { formatCompact, formatMarketCap, formatMarketDate, formatMarketDateTime, formatNumber, formatPrice, formatPercent }] = await Promise.all([getT(), getLocale(), getFormat()]);
  const fairValue = await getCanonicalFairValue(ticker);
  const tk = encodeURIComponent(ticker);
  const rows: React.ReactNode[] = [];
  // Jerarquía de cifras (UBER, retest 15-dic: 160,54 / 188,42 / 158,25 /
  // 190 compitiendo en la misma pantalla): la ÚNICA cifra oficial es el
  // valor justo canónico de FairValueCard. El escenario base del modelo
  // y el objetivo de analistas son referencias de reconciliación: van
  // plegados tras un toque, no como filas rivales del titular.
  const reconciliationRows: React.ReactNode[] = [];

  // Sin fila «escenario base del modelo»: la base oficial es la de la
  // lectura canónica y ya va en FairValueCard («Esperado · Base, misma
  // corrida que el valor justo»), de donde también sale el margen. La
  // base del modelo a largo plazo es OTRA corrida; pintarla aquí, aunque
  // plegada, dejaba dos «base» distintas en el mismo Resumen (re-test
  // 18-dic-2026). El modelo sigue en Valoración, con sus escenarios.
  const publishableModel = model && modelIsPublishable(model) ? model : null;

  // ROIC del modelo a largo plazo (ronda A11, datos-coherencia):
  // Valoración muestra «ROIC (modelo, proyectado) 142,9% / WACC 15,7%» del
  // escenario base (terminal_year) y el Resumen lo trae con la misma
  // etiqueta: sin «proyectado», un ROIC >100 % parece un error de cálculo
  // (A13 H-3: NVDA 142,9 %, AAPL 104,7 %). El ROIC realizado vive en el
  // historial de la tesis, con su propio rótulo «ROIC (realizado)».
  const terminalRoic = publishableModel?.scenarios?.base?.terminal_year?.roic ?? null;
  const modelWacc = publishableModel?.assumptions?.wacc?.value ?? null;
  if (terminalRoic !== null && Number.isFinite(terminalRoic)) {
    rows.push(
      <Row
        href={`/research/${tk}?view=valoracion#modelo`}
        key="roic"
        ariaLabel={t('research.glance.roicLabel')}
        label={<GlossaryTerm k="roic">{t('research.glance.roicLabel')}</GlossaryTerm>}
        explain={t('research.glance.roicExplain')}
        note={model?.as_of_period ? t('research.glance.roicNote', { period: model.as_of_period }) : undefined}
        value={modelWacc !== null && Number.isFinite(modelWacc)
          ? `${formatPercent(terminalRoic, { digits: 1 })} / ${formatPercent(modelWacc, { digits: 1 })}`
          : formatPercent(terminalRoic, { digits: 1 })}
      />,
    );
  }

  // UN solo objetivo en toda la ficha: la MEDIA del consenso
  // (canonicalAnalystTarget). Antes Vistazo mostraba la mediana (230,00 US$)
  // mientras Valoración mostraba la media (245,24 US$): dos «objetivos»
  // distintos para la misma empresa (auditoría 6, hallazgo 5).
  // A13 H-5: un solo «objetivo de analistas» en toda la ficha, con su
  // fecha; el panel de historial ya no pinta su media simple, que era
  // una segunda cifra para la misma métrica (BRK.B: 564 frente a 628). La media es el agregado NO OFICIAL
  // del proveedor: el nº de firmas que se muestra es el del detalle por
  // firma (rows, con tope y posible prensa), no el N del consenso, que el
  // proveedor no declara; atribuírselo inventaría la procedencia.
  const analystTarget = canonicalAnalystTarget(analysts);
  if (analystTarget !== null) {
    const sameUnit = sameTargetUnit(analystTarget.currency, liveCurrency);
    // Misma banda 0,2x-5x que gráfico/valor justo: fuera de ella no se
    // publica el potencial (objetivo de otra base/unidad disfrazado).
    const recorridoRaw = sameUnit && livePrice !== null && Number.isFinite(livePrice) && livePrice > 0
      ? (analystTarget.value - livePrice) / livePrice
      : null;
    const recorrido = recorridoRaw !== null && plausibleUpsidePct(recorridoRaw * 100) !== null
      ? recorridoRaw
      : null;
    const firms = analysts?.rows?.length ?? 0;
    const firmsDate = analystTarget.fetchedAt > 0
      ? t('research.glance.analystsFirmsDate', {
        count: firms,
        date: formatMarketDate(analystTarget.fetchedAt * 1000),
      })
      : null;
    const analystNotes = [
      recorrido !== null && livePrice !== null ? t('research.glance.meanUpside', { pct: formatPercent(recorrido, { digits: 1, signDisplay: 'always' }), price: formatPrice(livePrice, analystTarget.currency) }) : null,
      firms > 0 ? firmsDate : null,
    ].filter((note): note is string => note !== null);
    reconciliationRows.push(
      <Row
        href={`/research/${tk}?view=valoracion#analistas`}
        key="analistas"
        label={t('research.glance.analystsLabel')}
        explain={t('research.glance.analystsExplain')}
        note={analystNotes.length ? analystNotes.join(' · ') : undefined}
        value={t('research.glance.meanValue', { price: formatPrice(analystTarget.value, analystTarget.currency) })}
      />,
    );
  }

  // Datos clave estilo Stock Analysis (REA, 31-oct-2026): solo con dato real
  // de una fuente gratuita; cada nota dice de dónde sale.
  const earnings = keyStats?.next_earnings ?? null;
  if (earnings) {
    const status = earnings.confirmed === true ? t('research.glance.earningsConfirmed')
      : earnings.confirmed === false ? t('research.glance.earningsEstimated') : undefined;
    rows.push(<Row key="resultados" label={t('research.glance.earningsLabel')} note={status} value={formatMarketDate(earnings.date)} />);
  }
  const exDividend = keyStats?.ex_dividend ?? null;
  if (exDividend) {
    rows.push(
      <Row
        key="exdividendo"
        label={exDividend.upcoming ? t('research.glance.exDividendNext') : t('research.glance.exDividendLast')}
        explain={t('research.glance.exDividendExplain')}
        value={formatMarketDate(exDividend.date)}
      />,
    );
  }
  // Rango de 52 semanas canónico: el rango guardado ampliado con el precio
  // vivo (canonical52WeekRange). Antes un precio vivo por debajo del mínimo
  // declarado (125,15 US$ frente a un mínimo de 125,53 US$) quedaba fuera
  // del rango que la propia ficha declaraba (auditoría 6, hallazgo 5).
  // Ronda A11: el mínimo ampliado por el precio vivo SE VE como «el
  // mínimo es el precio de ahora» dos días seguidos (125,41 y 125,13 US$
  // en NVDA) y parece un rango roto. La nota dice ahora de qué fecha es
  // cada extremo y si el vivo lo amplió («hoy»): un mínimo nuevo es un
  // dato, no un bug. Sin fechas guardadas (rango de Yahoo) no se inventa
  // ninguna: la nota lo dice explícitamente (A13 H-4).
  const storedRange = keyStats?.range_52w ?? null;
  const rangeCurrency = keyStats?.currency;
  const range = canonical52WeekRange(storedRange, livePrice, rangeCurrency, liveCurrency);
  if (range && storedRange && rangeCurrency && chartPriceUnit(rangeCurrency)) {
    const fmt = (value: number) => formatPrice(value, rangeCurrency);
    const lowExtended = range.extended && livePrice !== null && livePrice < storedRange.low;
    const highExtended = range.extended && livePrice !== null && livePrice > storedRange.high;
    const lowLabel = lowExtended
      ? priceObservation ?? t('research.glance.quoteUndated')
      : storedRange.low_date ? formatMarketDate(storedRange.low_date) : null;
    const highLabel = highExtended
      ? priceObservation ?? t('research.glance.quoteUndated')
      : storedRange.high_date ? formatMarketDate(storedRange.high_date) : null;
    const rangeNotes = [
      lowLabel !== null && highLabel !== null
        ? t('research.glance.range52wDates', { low: lowLabel, high: highLabel })
        : null,
      range.extended ? t('research.glance.range52wExtended') : null,
      storedRange.source.startsWith('Yahoo') ? t('research.glance.range52wYahooNoDates') : t('research.glance.sourceOwnCloses'),
    ].filter((note): note is string => note !== null);
    rows.push(
      <Row
        key="rango52"
        label={t('research.glance.range52wLabel')}
        explain={t('research.glance.rangeExplain')}
        note={rangeNotes.length ? rangeNotes.join(' · ') : undefined}
        value={`${fmt(range.low)} – ${fmt(range.high)}`}
      />,
    );
  }
  const beta = keyStats?.beta ?? null;
  if (beta) {
    rows.push(
      <Row
        key="beta"
        label={<GlossaryTerm k="beta">{t('research.glance.betaLabel')}</GlossaryTerm>}
        explain={t('research.glance.betaExplain')}
        note={t('research.glance.betaNote')}
        value={formatNumber(beta.value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
      />,
    );
  }

  // Bloque de tamaño, valoración e ingresos: el inversor debe poder responder
  // «qué tamaño tiene, a qué múltiplo cotiza y cuánto reparte» sin salir.
  const statCurrency = rangeCurrency ?? keyStats?.currency ?? currency ?? null;
  // Frescura de key-stats (A16-5/A17): Yahoo se cachea hasta 6 h y
  // fetched_at ya viajaba sin pintarse; sin hora de lectura, capitalización
  // ≠ precio vivo × acciones parecía un error de cálculo.
  const keyStatsReadAt = keyStats && keyStats.fetched_at > 0
    ? t('research.glance.readAt', { when: formatMarketDateTime(keyStats.fetched_at * 1000) })
    : null;
  const yahooNote = [t('research.dividends.sourceYahoo'), keyStatsReadAt].filter(Boolean).join(' · ');
  if (keyStats?.market_cap != null) {
    // Capitalización canónica única (A18): la misma lectura backend que
    // las listas, con fuente y fecha del hecho; Yahoo solo de respaldo
    // declarado (caché ≤6 h) cuando la base no tiene hecho.
    const capSource = keyStats.market_cap_source ?? null;
    // Base de acciones a la vista (ASTS: capitalización +25,3 % sobre
    // precio x acciones de Yahoo sin decir qué recuento usaba). Derivada:
    // el recuento que entró en el producto. De proveedor: su base no
    // consta y se dice, nunca se rotula diluida por la diferencia.
    const capDate = keyStats.market_cap_as_of ? formatMarketDate(keyStats.market_cap_as_of) : '—';
    const capBasis = keyStats.market_cap_basis ?? null;
    const capNote = capBasis?.startsWith('reported_shares_outstanding')
      ? t('research.glance.marketCapBasisOutstanding', { date: capDate })
      : capBasis?.startsWith('derived_net_income_over_eps')
        ? t('research.glance.marketCapBasisDilutedAvg', { date: capDate })
        : capBasis === 'vendor_reported' && capSource
          ? t('research.glance.marketCapBasisVendor', { source: capSource, date: capDate })
          : capSource && !capSource.startsWith('Yahoo')
            ? t('research.glance.marketCapCanonicalNote', { source: capSource, date: capDate })
            : yahooNote;
    rows.push(
      <Row
        key="marketcap"
        label={<GlossaryTerm k="capitalizacion">{t('research.glance.marketCapLabel')}</GlossaryTerm>}
        explain={t('research.glance.marketCapExplain')}
        note={capNote}
        value={formatMarketCap(keyStats.market_cap, statCurrency)}
      />,
    );
  }
  // PER canónico = precio vivo / BPA TTM (canonicalPer). Antes se pintaba
  // el PER que trae Yahoo (13,2x) mientras la tesis calculaba 14,1x con
  // otro precio y otro BPA (auditoría 6, hallazgo 5). Sin precio vivo o sin
  // BPA TTM positivo no hay PER: la fila no se pinta, nunca se rellena con
  // el PER de otra fecha.
  const eps = canonicalEpsTtm(ttm);
  const epsPeriodEnd = canonicalEpsTtmPeriodEnd(ttm);
  const epsProvenance = canonicalEpsTtmProvenance(ttm);
  const quote = livePrice !== null && liveCurrency ? { price: livePrice, currency: liveCurrency } : null;
  const canonicalPe = canonicalPer(quote, eps, adrBasis(keyStats));
  if (canonicalPe !== null) {
    // Un solo PER con fuente y fecha (vivo 2026-12-11: «15,9x» sin decir de
    // dónde salía, frente a «14,1x» en la misma ficha). La nota dice que es
    // precio vivo / BPA TTM y a qué fecha cierra el BPA; sin cierre no hay
    // PER canónico, así que la nota siempre está cuando la fila se pinta.
    // Con BPA INFERIDO la nota lo marca (A15-6): el PER derivado no se
    // rotula OFICIAL, pero tampoco se presenta como si el BPA lo fuera.
    const perNote = epsPeriodEnd
      ? t('research.glance.perSourceNote', { date: formatMarketDate(epsPeriodEnd) })
        + (priceObservation ? ` · ${priceObservation}` : '')
        + (epsProvenance === 'INFERIDO' ? ` · ${t('research.glance.epsInferred')}` : '')
      : undefined;
    rows.push(
      <Row
        key="per"
        label={<GlossaryTerm k="per">{t('research.glance.peLabel')}</GlossaryTerm>}
        explain={t('research.glance.peExplain')}
        note={perNote}
        value={`${formatNumber(canonicalPe, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}x`}
      />,
    );
  }
  if (eps) {
    // La fila del BPA lleva el mismo cierre y la misma procedencia que el
    // panel TTM (A15-6): antes era la única cifra de Vistazo sin fecha ni
    // procedencia, y no se podía saber si era el BPA del PER.
    rows.push(
      <Row
        key="bpa"
        label={<GlossaryTerm k="bpa">{t('research.glance.epsLabel')}</GlossaryTerm>}
        explain={t('research.glance.epsExplain')}
        note={epsPeriodEnd && epsProvenance
          ? t('research.glance.epsNote', {
            date: formatMarketDate(epsPeriodEnd),
            provenance: ttmProvenanceLabel(epsProvenance, locale),
          })
          : undefined}
        value={formatPrice(eps.value, eps.currency)}
      />,
    );
  }
  // Una sola rentabilidad canónica (ronda A11): el derivado DPS / precio
  // vivo, sin fallback al ratio del proveedor (otra definición, de otra
  // fecha). Sin precio vivo no se pinta la fila, nunca un 0,41 % de Yahoo
  // junto a un 0,80 % derivado en otra vista.
  const dividendYield = dividendYieldReading(keyStats, livePrice, liveCurrency, { providerFallback: false });
  if (dividendYield) {
    // Payout canónico = DPS / BPA TTM canónico (canonicalPayout, mismo BPA
    // que el PER). Antes se pintaba el payout_ratio de Yahoo junto al
    // rendimiento derivado y no reconciliaba con ningún BPA de la ficha
    // (auditoría 7, hallazgo e; re-auditoría a10). Sin DPS, sin BPA TTM
    // canónico o con divisas distintas no hay payout: cae a la nota de
    // dividendo anual, nunca al payout de Yahoo.
    const payout = sameTargetUnit(keyStats?.currency, eps?.currency)
      ? canonicalPayout(keyStats?.dividend_rate, eps?.value, adrBasis(keyStats))
      : null;
    const dividendCurrency = keyStats?.currency;
    const dividendRate = keyStats?.dividend_rate;
    const payoutOrRate = payout != null
      ? t('research.glance.payoutNote', { pct: formatPercent(payout, { digits: 1 }) })
      : dividendRate != null && dividendCurrency
        ? t('research.glance.dividendRateNote', { amount: formatPrice(dividendRate, dividendCurrency) })
        : undefined;
    const dividendNote = dividendYield.kind === 'provider'
      ? [t('research.dividends.sourceYahoo'), payoutOrRate].filter(Boolean).join(' · ')
      : payoutOrRate;
    rows.push(
      <Row
        key="dividendyield"
        label={<GlossaryTerm k="dividend_yield">{t('research.glance.dividendYieldLabel')}</GlossaryTerm>}
        explain={payout != null ? t('research.glance.payoutExplain') : undefined}
        note={dividendNote}
        value={formatPercent(dividendYield.value, { digits: 2 })}
      />,
    );
  }
  if (keyStats?.volume != null) {
    rows.push(
      <Row
        key="volume"
        label={t('research.glance.volumeLabel')}
        note={[keyStats.avg_volume != null
          ? t('research.glance.volumeAvgNote', { amount: formatCompact(keyStats.avg_volume, { maximumFractionDigits: 1 }) })
          : t('research.dividends.sourceYahoo'), keyStatsReadAt].filter(Boolean).join(' · ')}
        value={formatCompact(keyStats.volume, { maximumFractionDigits: 1 })}
      />,
    );
  }
  if (keyStats?.shares_outstanding != null) {
    // Recuento oficial de portada (todas las clases) cuando existe; Yahoo
    // solo de respaldo rotulado. Antes era siempre Yahoo (una clase en
    // ASTS) junto a una capitalización sobre todas: no cuadraba y el
    // texto decía que era el recuento de la capitalización.
    const sharesBasis = keyStats.shares_outstanding_basis ?? null;
    const sharesNote = sharesBasis === 'cover' || sharesBasis === 'class_sum'
      ? keyStats.shares_outstanding_as_of
        ? t('research.glance.sharesCoverNote', { date: formatMarketDate(keyStats.shares_outstanding_as_of) })
        : undefined
      : yahooNote;
    rows.push(
      <Row
        key="shares"
        label={sharesBasis === 'class_sum' ? t('research.glance.sharesAllClassesLabel') : t('research.glance.sharesLabel')}
        explain={t('research.glance.sharesExplain')}
        note={sharesNote}
        value={formatCompact(keyStats.shares_outstanding, { maximumFractionDigits: 1 })}
      />,
    );
  }
  if (keyStats?.shares_diluted != null) {
    // Media diluida del ejercicio, rotulada aparte con su diferencia
    // frente al recuento de hoy: mezclarlas era el +25,3 % sin explicar.
    const dilutedPct = keyStats.shares_outstanding != null && keyStats.shares_outstanding > 0
      ? (keyStats.shares_diluted - keyStats.shares_outstanding) / keyStats.shares_outstanding
      : null;
    rows.push(
      <Row
        key="shares-diluted"
        label={t('research.glance.sharesDilutedLabel')}
        explain={dilutedPct !== null
          ? t('research.glance.sharesDilutedExplain', { pct: formatPercent(dilutedPct, { digits: 1, signDisplay: 'always' }) })
          : undefined}
        note={[
          keyStats.shares_diluted_as_of
            ? t('research.glance.sharesDilutedNote', { date: formatMarketDate(keyStats.shares_diluted_as_of) })
            : null,
          // Media diluida MENOR que las en circulación de hoy: es la
          // media de un ejercicio anterior al recuento de portada (p.
          // ej. tras una ampliación), no el mismo recuento ni un error
          // de signo. Sin decirlo, 300 M «diluidas» frente a 390 M en
          // circulación se leía como contradicción.
          dilutedPct !== null && dilutedPct < 0
            ? t('research.glance.sharesDilutedBelowNote')
            : null,
        ].filter(Boolean).join(' · ') || undefined}
        value={formatCompact(keyStats.shares_diluted, { maximumFractionDigits: 1 })}
      />,
    );
  }

  // Ideas rápidas verificables: recompras declaradas (SEC), compromisos de
  // la directiva y calidad financiera (marco de foso).
  if (shareCapital && shareCapital.status === 'OFICIAL') {
    const ultimaRecompra = shareCapital.annual_flows
      .filter((flow) => flow.shares_repurchased || flow.common_stock_repurchased)
      .sort((a, b) => b.date.localeCompare(a.date))[0];
    rows.push(
      <Row
        href={`/research/${tk}?view=valoracion#dilucion`}
        key="recompras"
        label={t('research.glance.buybacksLabel')}
        value={ultimaRecompra ? t('research.glance.buybackYes', { year: ultimaRecompra.date.slice(0, 4) }) : t('research.glance.buybackNone')}
      />,
    );
  }
  if (credibility) {
    const grade = Object.hasOwn(GRADE_KEYS, credibility.grade) ? t(GRADE_KEYS[credibility.grade as keyof typeof GRADE_KEYS]) : credibility.grade;
    rows.push(
      <Row
        href={`/research/${tk}?view=fuentes#directiva`}
        key="directiva"
        label={t('research.glance.credibilityLabel')}
        explain={t('research.glance.credibilityExplain')}
        note={credibility.counts.open > 0 ? (credibility.counts.open === 1 ? t('research.glance.commitmentsOpen.one', { count: credibility.counts.open }) : t('research.glance.commitmentsOpen.other', { count: credibility.counts.open })) : undefined}
        value={`${formatPercent(credibility.score, { digits: 0 })} · ${grade}`}
      />,
    );
  }
  // `quality_moat_score_v2` es un recuento de 0 a 8 criterios, no una nota
  // sobre 100. Un perfil no comparable (banco, cíclica, etapa temprana) se
  // omite aquí: el panel de detalle explica por qué. Antes AAPL salía «0/100»
  // mientras su foso decía «no evaluable».
  const moatTrace = moatScore?.calculation_trace as {
    checks?: Array<{ passed?: boolean | null }>;
    checks_evaluable?: number;
    checks_total?: number;
    score?: number;
    score_comparable?: boolean;
  } | undefined;
  const moatChecks = moatTrace?.checks ?? [];
  const moatEvaluable = moatTrace?.checks_evaluable ?? moatChecks.filter((check) => check.passed !== null && check.passed !== undefined).length;
  const moatPassed = moatTrace?.score ?? moatChecks.filter((check) => check.passed === true).length;
  const moatTotal = moatTrace?.checks_total ?? moatChecks.length;
  if (moatTrace?.score_comparable !== false && moatEvaluable > 0 && typeof moatPassed === 'number') {
    rows.push(
      <Row
        href={`/research/${tk}#foso`}
        key="foso"
        label={t('research.glance.moatLabel')}
        explain={t('research.glance.moatExplain')}
        note={t('research.glance.moatChecksNote', { total: moatTotal || moatEvaluable })}
        value={`${formatNumber(moatPassed, { maximumFractionDigits: 0 })}/${moatEvaluable}`}
      />,
    );
  }

  // La tarjeta canónica se pinta aunque no haya filas de vistazo: un «sin
  // valor justo publicable» con su motivo también es información.
  if (!rows.length && !reconciliationRows.length && !fairValue) return null;
  return (
    // div, no <aside aria-label>: el landmark complementary nombrado con el
    // MISMO texto que el h2 anunciaba «Vistazo rápido» dos veces (misma
    // clase de duplicado que «Resumen de decisión», QA 15-dic-2026).
    <div className="surface-card h-fit rounded-xl border border-gray-700/60 bg-surface-1 p-4">
      <h2 className="text-sm font-semibold text-gray-200">{t('research.glance.title')}</h2>
      <FairValueCard compact liveCurrency={liveCurrency} livePrice={livePrice} locale={locale} priceObservation={priceObservation} reading={fairValue} ticker={ticker} />
      {reconciliationRows.length ? (
        <details className="mt-2 border-b border-gray-800/70 pb-2" data-testid="glance-reconciliation">
          <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300">
            {t('research.glance.reconciliationTitle')}
          </summary>
          <p className="text-sm leading-5 text-gray-400">{t('research.glance.reconciliationNote')}</p>
          <ul>{reconciliationRows}</ul>
        </details>
      ) : null}
      {rows.length ? <ul className="mt-1">{rows}</ul> : null}
    </div>
  );
}
