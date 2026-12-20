import Link from 'next/link';

import { isValidCurrencyCode, createFormatters, marginOfSafetyDisplay } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { RATING_KEYS } from '@/lib/research/rating-keys';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import { fairValueLabelText } from '@/lib/portfolio/holding-signals';
import type { components } from '@/lib/research/openapi.generated';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import { canShowThesisFigures, type ThesisTextVersion } from '@/components/research/ThesisSummary';
import CashBurnVerdict from '@/components/research/CashBurnVerdict';
import { InfoTip } from '@/components/ui/info-tip';
import { cashBurnEvidenceFromThesis, isCashBurn } from '@/lib/research/cash-burn';
import { upcomingCatalysts } from '@/lib/research/catalyst-label';
import { invalidationFromSameRun } from '@/lib/research/valuation-run-coherence';
import { assessSafetyMargin } from '@/lib/research/valuation-summary';

type DecisionThesis = ThesisTextVersion & {
  rating?: string | null;
  decision_valuation?: components['schemas']['SnapshotThesisDecisionValuationOut'] | null;
  catalysts?: unknown[] | null;
  invalidation_criteria?: unknown[] | null;
};

function text(value: unknown): string | null {
  if (typeof value === 'string') return value.trim() || null;
  if (value && typeof value === 'object') {
    const label = (value as { label?: unknown }).label;
    return typeof label === 'string' && label.trim() ? label.trim() : null;
  }
  return null;
}

function catalystText(value: unknown, estimatedLabel: string, formatDate: (value: string) => string): string | null {
  const label = text(value);
  if (!label) return null;
  if (!value || typeof value !== 'object') return label;
  const item = value as { date?: unknown; estimated?: unknown };
  const date = typeof item.date === 'string' && item.date.trim() ? item.date.trim() : null;
  const suffix = item.estimated === true ? ` · ${estimatedLabel}` : '';
  return date ? `${label} · ${formatDate(date)}${suffix}` : label;
}

/**
 * Reserva honesta mientras la tarjeta espera la cotización viva y el valor
 * canónico (LiveThesisDecisionCard). Antes el fallback del Suspense pintaba
 * la tarjeta SIN precio vivo: precio/margen salían «N/D» o fechados de la
 * tesis durante un instante y luego saltaban a las cifras vivas (destello
 * N/D al cargar la ficha). Un esqueleto dice «cargando» sin declarar una
 * ausencia que aún no se sabe si existe; el N/D solo aparece cuando la
 * lectura ya resolvió y de verdad no hay cifra.
 */
export function ThesisDecisionCardSkeleton({ locale = DEFAULT_LOCALE }: { locale?: Locale }) {
  const t = createTranslator(locale);
  return (
    <div
      aria-busy="true"
      className="surface-card rounded-xl border border-teal-500/30 bg-surface-1 p-4 sm:p-5"
      data-testid="thesis-decision-card-skeleton"
      role="status"
    >
      <span className="sr-only">{t('common.states.loading')}</span>
      <div aria-hidden="true" className="animate-pulse">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="h-4 w-40 rounded bg-gray-800" />
          <div className="h-5 w-24 rounded-full bg-gray-800" />
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2">
          {[0, 1, 2].map((i) => (
            <div className="rounded-lg border border-gray-700/50 bg-surface-2/50 px-2.5 py-2" key={i}>
              <div className="h-3 w-3/4 rounded bg-gray-800" />
              <div className="mt-2 h-4 w-1/2 rounded bg-gray-800" />
            </div>
          ))}
        </div>
        <div className="mt-3 h-3 w-2/3 rounded bg-gray-800" />
      </div>
    </div>
  );
}

/**
 * Tarjeta decisional de la tesis: veredicto, valor esperado, margen,
 * catalizadores y regla de invalidación en una sola vista. Solo usa lo que ya
 * está persistido; si una cifra no es publicable, no la inventa.
 */
export function ThesisDecisionCard({
  thesis,
  model,
  locale = DEFAULT_LOCALE,
  compact = false,
  responsive = false,
  ticker,
  livePrice = null,
  canonicalFairValue = null,
}: {
  thesis: DecisionThesis;
  model: { publishable: boolean } | null | undefined;
  currency?: string | null;
  locale?: Locale;
  /** Variante de una pantalla para móvil: veredicto y cifras, sin listas. */
  compact?: boolean;
  /**
   * Una sola tarjeta en el DOM: compacta por debajo de xl y completa
   * desde xl. Antes la ficha montaba dos copias (xl:hidden +
   * hidden xl:block) con las mismas cifras y enlaces duplicados.
   */
  responsive?: boolean;
  ticker?: string;
  /**
   * Cotización verificada de la cabecera con su etiqueta de sesión.
   * El margen requiere también moneda y base comparables.
   */
  livePrice?: { price: number; currency: string; label: string } | null;
  /**
   * Valor justo canónico (la MISMA lectura que Vistazo: getCanonicalFairValue).
   * Auditoría 6, hallazgo 8: Vistazo mostraba 198,50 US$ (lectura canónica)
   * mientras esta caja mostraba 209,01 US$ (expected_value guardado en la
   * tesis). Con valor canónico publicable, «Valor esperado» es el canónico;
   * sin él, la caja sigue mostrando el de la tesis con su fecha, sin inventar.
   */
  canonicalFairValue?: CanonicalFairValue | null;
}) {
  // La tarjeta decide con cifras: un borrador legible no la sostiene.
  if (!canShowThesisFigures(thesis, model)) return null;
  const t = createTranslator(locale);
  // Quema de caja: veredicto del motor. Aunque la fila traiga valor esperado, margen o rating, no se pintan.
  if (isCashBurn(thesis.status)) {
    return (
      <div className="mt-4" data-testid="thesis-decision-cash-burn">
        <div className="flex items-start justify-between gap-2">
          <CashBurnVerdict evidence={cashBurnEvidenceFromThesis(thesis)} headingAs="h3" locale={locale} ticker={ticker ?? ''} />
          <InfoTip label={t('research.thesisDecision.title')}><p>{t('research.thesisDecision.disclaimerShort')}</p></InfoTip>
        </div>
      </div>
    );
  }
  const fmt = createFormatters(locale);
  const money = (value: number | null | undefined, unit: string | null | undefined) => (
    value != null && Number.isFinite(value) && value > 0 && isValidCurrencyCode(unit) ? fmt.formatMoney(value, unit) : fmt.na
  );
  const verifiedBasis = (basis: unknown) => basis === 'ordinary_share' || basis === 'adr';
  // Una sola cifra canónica: si la lectura canónica existe, manda ella
  // (publicable, orientativa o antigua, etiquetada con método y fecha);
  // el esperado guardado en la tesis no compite como cifra rival cuando
  // el canónico es orientativo/caducado o no hay valor (mismo estado
  // honesto que Inicio/cartera/watchlist/screener). Solo sin lectura
  // canónica (no se pidió o falló la carga) se cae al esperado de la
  // tesis con su fecha, rotulado como de la tesis.
  const canonicalReading = canonicalFairValue ?? null;
  const canonical = canonicalReading && typeof canonicalReading.value === 'number'
    && Number.isFinite(canonicalReading.value) && canonicalReading.value > 0 ? canonicalReading : null;
  const snapshot = thesis.decision_valuation;
  // Canónica antigua: no compite como valor actual en esta tarjeta (su
  // sitio es FairValueCard, rotulada desactualizada). Aquí manda la
  // corrida de la tesis mostrada —esperado, margen fechado e
  // invalidación de la misma versión— y la nota declara la antigua.
  const staleCanonical = canonical?.stale === true;
  const expectedCurrency = canonical && !staleCanonical ? canonical.currency : canonicalReading && !staleCanonical ? canonicalReading.currency : snapshot?.currency;
  const expectedBasis = canonical && !staleCanonical ? canonical.share_basis : canonicalReading && !staleCanonical ? canonicalReading.share_basis : snapshot?.share_basis;
  const expectedNumber = canonical && !staleCanonical
    ? (verifiedBasis(expectedBasis) ? canonical.value : null)
    : canonicalReading && !staleCanonical ? null
    : verifiedBasis(expectedBasis) ? snapshot?.expected_value : null;
  const expected = money(expectedNumber, expectedCurrency);
  const canonicalNote = canonical ? [
    // Procedencia como en el resto de la ficha (A14 N-2/A15): INFERIDO.
    t('researchShared.canonicalFairValue.provInferred'),
    canonical.label ? fairValueLabelText(canonical.label, locale) : null,
    canonical.as_of ? fmt.formatMarketDate(canonical.as_of) : t('researchShared.canonicalFairValue.noDate'),
    canonical.stale ? t('researchShared.canonicalFairValue.statusStale') : null,
    !canonical.publishable ? t('researchShared.canonicalFairValue.statusIndicative') : null,
  ].filter(Boolean).join(' · ')
    : canonicalReading ? [
      t('researchShared.canonicalFairValue.provNoData'),
      canonicalReading.reason ?? (canonicalReading.label ? fairValueLabelText(canonicalReading.label, locale) : null),
    ].filter(Boolean).join(' · ')
    : null;

  const generated = thesis.created_at ? fmt.formatMarketDate(thesis.created_at) : null;
  const sameUnit = (left?: string | null, right?: string | null) => {
    const a = chartPriceUnit(left);
    const b = chartPriceUnit(right);
    return Boolean(a && b && a.currency === b.currency && a.divisor === b.divisor);
  };
  const live = livePrice && Number.isFinite(livePrice.price) && livePrice.price > 0 && isValidCurrencyCode(livePrice.currency)
    ? livePrice : null;
  const snapshotDate = snapshot?.price_as_of ? fmt.formatMarketDate(snapshot.price_as_of) : null;
  const thesisPrice = snapshotDate ? money(snapshot?.price, snapshot?.price_currency) : fmt.na;
  const marginAgainst = (value: number | null | undefined, price: number | null | undefined) => (
    typeof price === 'number' && Number.isFinite(price) && price > 0
      && typeof value === 'number' && Number.isFinite(value) && value > 0
      ? marginOfSafetyDisplay((value - price) / value, value, locale) : fmt.na
  );
  // Margen fechado de la tesis (su propia corrida): solo compite en la
  // celda sin lectura canónica; con canónica va, si acaso, en la nota
  // fechada de abajo. Antes la nota leía el margen ya suprimido y decía
  // «margen N/D» junto al precio de la tesis que sí lo calculaba.
  const thesisMarginRaw = snapshotDate && verifiedBasis(snapshot?.share_basis) && sameUnit(snapshot?.currency, snapshot?.price_currency)
    ? marginAgainst(snapshot?.expected_value, snapshot?.price) : fmt.na;
  // Con lectura canónica, el margen histórico de la tesis no compite:
  // o sale del canónico publicable vigente contra el precio vivo, o N/D.
  const thesisMargin = !canonicalReading || staleCanonical ? thesisMarginRaw : fmt.na;
  // Live quotes reach this card only from the validated listing. A missing
  // basis, a currency mismatch or an unmatched quote must never inherit a
  // thesis margin. Historical and canonical pairs are kept separate.
  // Con cifra canónica, el margen vivo pasa por la MISMA guarda que
  // FairValueCard (assessSafetyMargin): publicable, vigente, banda
  // 0,2x-5x y suelo de señal ratio >0,5x. Antes esta tarjeta calculaba
  // el cociente en crudo y pintaba «≤ -100 %» donde la tarjeta de valor
  // justo retenía el margen con su motivo para la misma cifra y precio.
  const canonicalMargin = live && canonical && !staleCanonical
    && verifiedBasis(expectedBasis) && sameUnit(live.currency, expectedCurrency)
    ? assessSafetyMargin(live.price, live.currency, {
        value: canonical.value, currency: canonical.currency ?? null, label: canonical.label,
        as_of: canonical.as_of, publishable: canonical.publishable, stale: canonical.stale,
      }).value
    : null;
  const liveMargin = canonical && !staleCanonical
    ? (canonicalMargin === null ? fmt.na : marginOfSafetyDisplay(canonicalMargin, canonical.value, locale))
    : live && verifiedBasis(expectedBasis) && sameUnit(live.currency, expectedCurrency)
      ? marginAgainst(expectedNumber, live.price) : fmt.na;
  // Una sola verdad de precio: sin cotización viva, el precio fechado de la
  // tesis es el precio que hay; pintarlo N/D habiendo precio (solo porque el
  // valor esperado es el canónico) contradice la propia tarjeta. El margen
  // acompaña a ESE precio y a su fecha, nunca a un precio ausente.
  const price = live ? money(live.price, live.currency) : thesisPrice;
  // Margen N/D arriba y calculado en la nota de abajo era la
  // contradicción MSFT: si el par vivo no es comparable (divisa/base),
  // la celda muestra el margen fechado de la tesis con su rótulo, no
  // un N/D que la propia tarjeta desmiente.
  // Con lectura canónica y sin margen vivo comparable, la celda es N/D
  // de la corrida canónica: rotularla «Margen al <fecha de la tesis>»
  // atribuía ese N/D a la otra corrida.
  const marginIsThesisDated = !(live && liveMargin !== fmt.na) && (!canonicalReading || staleCanonical);
  const margin = live && liveMargin !== fmt.na ? liveMargin : thesisMargin;
  const priceLabel = live?.label ?? (snapshotDate
    ? t('research.thesisDecision.priceAtThesis', { date: snapshotDate })
    : t('research.thesisDecision.priceThesis'));
  const marginLabel = marginIsThesisDated && snapshotDate
    ? t('research.thesisDecision.marginAtThesis', { date: snapshotDate })
    : t('research.thesisDecision.margin');
  const thesisSnapshotNote = live && liveMargin !== fmt.na && snapshotDate && thesisPrice !== fmt.na && thesisMarginRaw !== fmt.na
    ? t('research.thesisDecision.snapshotNote', { date: snapshotDate, price: thesisPrice, margin: thesisMarginRaw })
    : null;
  // «Precio incompleto» es un rating persistido al generar la tesis: si
  // hoy hay cotización verificada en la propia tarjeta, repetirlo dice
  // que falta un precio que está justo debajo. Se omite el badge.
  // Rating desconocido: sin insignia. Pintar el código crudo en inglés
  // («strong accumulate») junto al veredicto traducido es ruido interno;
  // si el backend añade un rating, se mapea en RATING_KEYS o no se pinta.
  const rating = thesis.rating === 'incomplete_price' && (live || thesisPrice !== fmt.na) ? null
    : thesis.rating && RATING_KEYS[thesis.rating]
    ? t(RATING_KEYS[thesis.rating])
    : null;
  const catalysts = upcomingCatalysts(thesis.catalysts ?? [])
    .map((item) => catalystText(item, t('research.memo.estimated'), (value) => fmt.formatUserDate(value, { dateStyle: 'medium' })))
    .filter((item): item is string => Boolean(item))
    .slice(0, 3);
  // Misma corrida que el margen: si la cifra/margen salen de la lectura
  // canónica del motor o de otra versión de tesis, la invalidación de
  // esta tesis no se pinta junto a ellos (sigue en su sección, fechada).
  const invalidations = invalidationFromSameRun(thesis.version, staleCanonical ? null : canonicalReading)
    ? (thesis.invalidation_criteria ?? []).map(text).filter((item): item is string => Boolean(item)).slice(0, 3)
    : [];

  // div, no <section aria-label>: un region nombrado con el MISMO texto que
  // el h3 hacía que «Resumen de decisión» se anunciara dos veces en el árbol
  // de accesibilidad (QA 15-dic-2026). El h3 ya da nombre y estructura.
  return (
    <div
      className={`surface-card rounded-xl border border-teal-500/30 bg-surface-1 p-4 sm:p-5 ${compact || responsive ? '' : 'mt-4'}`}
      data-testid="thesis-decision-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1">
          <h3 className="text-sm font-semibold tracking-tight text-teal-200">{t('research.thesisDecision.title')}</h3>
          <InfoTip label={t('research.thesisDecision.title')}><p>{t('research.thesisDecision.disclaimerShort')}</p></InfoTip>
        </div>
        {rating ? (
          <span className="inline-flex items-center rounded-full border border-teal-500/30 bg-teal-500/10 px-2.5 py-0.5 text-xs font-semibold text-teal-200">
            {generated
              ? t('research.thesisDecision.ratingDated', { rating, date: generated })
              : t('research.thesisDecision.ratingUndated', { rating })}
          </span>
        ) : null}
      </div>
      {/* auto-fit+minmax(8rem) (patrón de PortfolioSummary): con sm:grid-cols-3
          fijo, la tarjeta gemela a xl (~297px) daba vías de ~70px y «164,69 US$"
          (99px, con NBSP no parte) se montaba sobre la celda vecina — medido en
          prod a 1280px, 3 dic 2026. Ahora la tarjeta apila las celdas cuando no
          caben 3 columnas de 128px. */}
      {/* Compacta (<xl, primera pantalla): las 3 cifras en UNA fila también
          en móvil. Apiladas medían ~200px y empujaban el precio fuera del
          primer viewport; en fila la tarjeta entera cabe junto al precio. */}
      <dl className={`mt-3 grid gap-2.5 text-sm sm:[grid-template-columns:repeat(auto-fit,minmax(8rem,1fr))] ${compact || responsive ? 'grid-cols-3 gap-2' : ''}`}>
        <div className={`rounded-lg border border-gray-700/50 bg-surface-2/50 ${responsive ? 'min-w-0 px-2.5 py-2 xl:px-3 xl:py-2.5' : compact ? 'min-w-0 px-2.5 py-2' : 'px-3 py-2.5'}`}>
          <dt className={`font-medium uppercase text-gray-500 ${responsive ? 'text-xs leading-tight tracking-normal xl:text-xs xl:tracking-wider' : compact ? 'text-xs leading-tight tracking-normal' : 'text-xs tracking-wider'}`}>{canonicalReading && !staleCanonical ? t('research.thesisDecision.canonicalExpected') : t('research.thesisDecision.expected')}</dt>
          <dd className={`mt-1 font-semibold tracking-tight tabular-nums text-gray-100 ${responsive ? 'text-[15px] leading-tight [overflow-wrap:anywhere] sm:text-base' : compact ? 'text-[15px] leading-tight [overflow-wrap:anywhere] sm:text-base' : 'text-base'}`}>{expected}</dd>
        </div>
        <div className={`rounded-lg border border-gray-700/50 bg-surface-2/50 ${responsive ? 'min-w-0 px-2.5 py-2 xl:px-3 xl:py-2.5' : compact ? 'min-w-0 px-2.5 py-2' : 'px-3 py-2.5'}`}>
          <dt className={`font-medium uppercase text-gray-500 ${responsive ? 'text-xs leading-tight tracking-normal xl:text-xs xl:tracking-wider' : compact ? 'text-xs leading-tight tracking-normal' : 'text-xs tracking-wider'}`}>{priceLabel}</dt>
          <dd className={`mt-1 font-semibold tracking-tight tabular-nums text-gray-100 ${responsive ? 'text-[15px] leading-tight [overflow-wrap:anywhere] sm:text-base' : compact ? 'text-[15px] leading-tight [overflow-wrap:anywhere] sm:text-base' : 'text-base'}`}>{price}</dd>
        </div>
        <div className={`rounded-lg border border-gray-700/50 bg-surface-2/50 ${responsive ? 'min-w-0 px-2.5 py-2 xl:px-3 xl:py-2.5' : compact ? 'min-w-0 px-2.5 py-2' : 'px-3 py-2.5'}`}>
          <dt className={`font-medium uppercase text-gray-500 ${responsive ? 'text-xs leading-tight tracking-normal xl:text-xs xl:tracking-wider' : compact ? 'text-xs leading-tight tracking-normal' : 'text-xs tracking-wider'}`}>{marginLabel}</dt>
          <dd className={`mt-1 font-semibold tracking-tight tabular-nums text-gray-100 ${responsive ? 'text-[15px] leading-tight [overflow-wrap:anywhere] sm:text-base' : compact ? 'text-[15px] leading-tight [overflow-wrap:anywhere] sm:text-base' : 'text-base'}`}>{margin}</dd>
        </div>
      </dl>
      {canonicalNote ? (
        <p className="mt-2 text-xs text-gray-500" data-testid="thesis-decision-canonical-note">{canonicalNote}</p>
      ) : null}
      {thesisSnapshotNote ? (
        <p className="mt-2 text-xs text-gray-500" data-testid="thesis-decision-snapshot-note">{thesisSnapshotNote}</p>
      ) : null}
      {/* auto-fit+minmax(14rem): a xl la tarjeta queda a ~297px (xl:grid-cols-2
          de la zona de tesis) y md:grid-cols-2 fijo daba columnas de ~106px —
          se leía, pero cada ítem partía casi cada palabra (medido en prod a
          1280px, 3 dic 2026). Apila cuando no caben dos columnas de 224px. */}
      {(!compact || responsive) && (catalysts.length > 0 || invalidations.length > 0) ? (
        <div className={`mt-4 grid gap-4 ${responsive ? 'hidden xl:grid' : ''} border-t border-gray-700/40 pt-4 md:[grid-template-columns:repeat(auto-fit,minmax(14rem,1fr))]`}>
          {catalysts.length > 0 ? (
            <div className="text-sm">
              <p className="text-xs font-semibold uppercase tracking-wider text-gray-500">{t('research.thesisDecision.catalysts')}</p>
              <ul className="mt-1.5 list-disc space-y-1 pl-5 leading-relaxed text-gray-300">
                {catalysts.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </div>
          ) : null}
          {invalidations.length > 0 ? (
            <div className="text-sm">
              <p className="text-xs font-semibold uppercase tracking-wider text-gray-500">{t('research.thesisDecision.invalidation')}</p>
              <ul className="mt-1.5 list-disc space-y-1 pl-5 leading-relaxed text-gray-300">
                {invalidations.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
      {/* El aviso «investigación, no asesoramiento» va tras la (i) del
          título, no como disclaimer visible en cada variante/fila. */}
      {responsive ? (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-x-3">
          {generated ? (
            <p className="hidden text-xs text-gray-500 xl:block">{t('research.thesisDecision.generated', { date: generated })}</p>
          ) : null}
          {ticker ? (
            <Link
              className="inline-flex min-h-11 items-center text-xs font-medium text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline sm:min-h-0 xl:hidden"
              href={`/research/${encodeURIComponent(ticker)}#tesis-actual`}
            >
              {t('research.thesisDecision.open')} →
            </Link>
          ) : null}
          <Link
            className="hidden min-h-11 items-center text-xs font-medium text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline sm:min-h-0 xl:inline-flex"
            href="/track-record"
          >
            {t('research.trackRecordPage.link')} →
          </Link>
        </div>
      ) : compact ? (
        <div className="mt-2 flex flex-wrap items-center justify-end gap-x-3">
          {ticker ? (
            <Link
              className="inline-flex min-h-11 items-center text-xs font-medium text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline sm:min-h-0"
              href={`/research/${encodeURIComponent(ticker)}#tesis-actual`}
            >
              {t('research.thesisDecision.open')} →
            </Link>
          ) : null}
        </div>
      ) : (
        <>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-gray-700/40 pt-3 text-xs">
          {generated ? (
            <p className="text-gray-500">{t('research.thesisDecision.generated', { date: generated })}</p>
          ) : (
            <span />
          )}
          <Link
            className="inline-flex min-h-11 items-center font-medium text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline sm:min-h-0"
            href="/track-record"
          >
            {t('research.trackRecordPage.link')} →
          </Link>
        </div>
        </>
      )}
    </div>
  );
}
