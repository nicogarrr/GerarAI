import Link from 'next/link';

import { canShowThesisFigures, canShowThesisText } from '@/components/research/ThesisSummary';
import { frameworkTerm } from '@/lib/research/framework-terms';
import { thesisMoney, thesisEps } from '@/lib/research/thesis-number-format';
import { thesisScenarioDisplay } from '@/lib/research/listed-share-values';
import { displayProbabilitiesPercent, probabilitiesFootToExpected } from '@/lib/research/scenario-probabilities';
import { createFormatters, isValidCurrencyCode, type Formatters, marginOfSafetyDisplay, NA, naFor } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';
import { RATING_KEYS } from '@/lib/research/rating-keys';
import CashBurnVerdict from '@/components/research/CashBurnVerdict';
import { cashBurnEvidenceFromThesis, isCashBurn } from '@/lib/research/cash-burn';
import { PROVENANCE_GROUPS, provenanceBasis, provenanceGroup } from '@/lib/research/provenance-groups';
import { isVerifiedOficial, provenanceUrls } from '@/lib/research/provenance-item';
import { capitalizeLabel, formatProvenanceValue } from '@/lib/research/provenance-format';
import { metricLabel } from '@/lib/research/metric-labels';
import { cleanThesisText } from '@/lib/research/thesis-text';
import { GlossaryTerm } from '@/components/GlossaryTerm';
import WaccRefreshButton from '@/components/research/WaccRefreshButton';
import InferInputsButton from '@/components/research/InferInputsButton';
import ScenarioAssumptions from '@/components/research/ScenarioAssumptions';
import ThesisMarkdownPager from '@/components/research/ThesisMarkdownPager';
import ThesisNarrativePager from '@/components/research/ThesisNarrativePager';
import { demoteEvidenceGaps } from '@/lib/research/thesis-reading-sections';
import { coerceInvalidationRules } from '@/lib/research/thesis-invalidation-rules';

import { splitMemoPages } from '@/lib/research/memo-pages';
import { Badge } from '@/components/ui/badge';
// Las piezas interactivas del memorando (alta de supuestos, reglas de
// invalidación y debate bull/bear) están bajo el pliegue y solo se usan al
// leer la tesis en profundidad: cargan diferidas (ver LazyMemoControls) para
// no inflar el JS inicial de /research/[ticker]. El paginador del memo
// completo se queda eager: es contenido SSR, no una isla interactiva.
import {
  LazyThesisHumanInputForm as ThesisHumanInputForm,
  LazyThesisArgumentChecks as ThesisArgumentChecks,
  LazyThesisInvalidationRulesForm as ThesisInvalidationRulesForm,
  LazyThesisDebatePanel as ThesisDebatePanel,
} from '@/components/research/LazyMemoControls';
import type { ResearchThesis } from '@/lib/actions/research.actions';
import type { GlossaryKey } from '@/lib/glossary';
import { thesisCatalystLabel, upcomingCatalysts } from '@/lib/research/catalyst-label';
import { modelIsPublishable } from '@/lib/research/coverage-state';
import { isPlaceholderThesisText } from '@/lib/research/thesis-placeholder';
import { thesisIsWithheld } from '@/lib/research/thesis-publication';

const STATUS_KEYS: Record<string, TranslationKey> = {
  final: 'research.memo.statusFinal', draft: 'research.memo.statusDraft', review: 'research.memo.statusReview',
  approved: 'research.memo.statusApproved', published: 'research.memo.statusPublished', rejected: 'research.memo.statusRejected',
  stale: 'research.memo.statusStale', draft_failed_audit: 'research.memo.statusDraftFailedAudit',
  changes_requested: 'research.memo.statusChangesRequested', insufficient_data: 'research.memo.insufficientData',
  quema_de_caja: 'researchShared.cashBurn.badge',
};

const CATALYST_TIME_KEYS: Record<string, TranslationKey> = {
  'time-pre-market': 'research.memo.beforeOpen', 'time-after-hours': 'research.memo.afterClose',
  'before-market': 'research.memo.beforeOpen', 'after-market': 'research.memo.afterClose',
};

/** Etiqueta traducida de un enum conocido; los desconocidos siguen por enumFallback. */
function keyedLabel(t: TranslateFn, keys: Record<string, TranslationKey>, value: string | null | undefined): string | null {
  return value && Object.hasOwn(keys, value) ? t(keys[value]) : null;
}

/** Enum sin clave conocida: humanizado (sin guiones bajos); vacío -> NA. */
function enumFallback(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return NA;
  return value.replaceAll('_', ' ');
}

/**
 * Importes de la tesis en la divisa del LISTADO (la misma que usa
 * ValuationView). Antes esta función fijaba el dólar: /research/ASML.AS pintaba
 * los mismos 1.522,60 como «US$» en la tesis y como «€» en la valoración. Sin
 * divisa válida el importe NO se pinta: NA, nunca una moneda inventada.
 */
function money(
  value: number | string | null | undefined,
  currency: string | null | undefined,
  locale: Locale = 'es',
): string {
  const parsed = typeof value === 'string' ? Number(value) : value;
  if (parsed === null || parsed === undefined || Number.isNaN(parsed)) return naFor(locale);
  if (!isValidCurrencyCode(currency)) return naFor(locale);
  return thesisMoney(parsed, currency, locale);
}

function ScoreBar({ label, value, scale = 'quality', legend }: { label: string; value: number | null | undefined; scale?: 'quality' | 'risk'; legend: string }) {
  // Score ausente o no numerico (backend antiguo sin el campo): N/D, nunca
  // «NaN/100» ni un 0/100 inventado (veracidad).
  const numeric = typeof value === 'number' && Number.isFinite(value) ? value : null;
  const clamped = numeric === null ? 0 : Math.max(0, Math.min(100, numeric));
  // 'quality': cuanto más alto, mejor. 'risk' (riesgo de valoración): cuanto
  // más alto, peor; sin invertir, una especulativa (75/100) salía en verde.
  const good = scale === 'risk' ? clamped < 40 : clamped >= 70;
  const mid = scale === 'risk' ? clamped < 70 : clamped >= 40;
  const tone = numeric === null ? 'bg-gray-800' : good ? 'bg-teal-400' : mid ? 'bg-gray-500' : 'bg-red-400';
  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="truncate text-gray-400">{label}</span>
        <span className="font-mono text-gray-300">{numeric === null ? 'N/D' : `${clamped}/100`}</span>
      </div>
      <div className="mt-1 h-1.5 w-full rounded-full bg-gray-800">
        <div className={`h-1.5 rounded-full ${tone}`} style={{ width: `${clamped}%` }} />
      </div>
      <div className="mt-0.5 text-xs leading-4 text-gray-500">{legend}</div>
    </div>
  );
}

function liveQuoteCaption(
  quote: { price: number; kind: 'live' | 'close'; asOf: string | null } | null | undefined,
  currency: string | null | undefined,
  locale: Locale,
  t: TranslateFn,
  formatDate: (value: string) => string,
): string | null {
  if (!quote || !Number.isFinite(quote.price) || quote.price <= 0) return null;
  const price = money(quote.price, currency, locale);
  if (quote.kind === 'live') return t('research.memo.livePriceNow', { price });
  return quote.asOf ? t('research.memo.closePriceOn', { price, date: formatDate(quote.asOf) }) : null;
}

function ScenarioCell({
  label,
  value,
  currency,
  probability,
  highlight = false,
  glossaryKey,
  caption,
  formatPercent,
  locale = 'es',
}: {
  formatPercent: Formatters['formatPercent'];
  locale?: Locale;
  label: string;
  value: number | string | null | undefined;
  currency: string | null | undefined;
  probability?: number | null;
  highlight?: boolean;
  glossaryKey?: GlossaryKey;
  /** Línea secundaria bajo el valor (p. ej. la fecha de la cotización). */
  caption?: string | null;
}) {
  return (
    <div
      className={`rounded-lg border p-3 ${
        highlight ? 'border-teal-800 bg-teal-950/20' : 'border-gray-800 bg-black/20'
      }`}
    >
      <div className="text-xs uppercase text-gray-500">
        {glossaryKey ? (
          <GlossaryTerm k={glossaryKey} icon={false}>
            {label}
          </GlossaryTerm>
        ) : (
          label
        )}
      </div>
      <div className="mt-1 text-base font-semibold text-gray-100">{money(value, currency, locale)}</div>
      {probability !== null && probability !== undefined ? (
        <div className="mt-0.5 text-xs text-gray-500">p = {formatPercent(probability, { digits: 0 })}</div>
      ) : null}
      {caption ? <div className="mt-0.5 text-xs text-gray-500">{caption}</div> : null}
    </div>
  );
}

/**
 * Layout estructurado de la tesis: hipotesis, escenarios con probabilidades,
 * scores de calidad, catalizadores con fecha y criterios de invalidacion,
 * seguidos del memorando completo en markdown. Mobile-first: los escenarios
 * apilan en 2 columnas y el resto en 1.
 *
 * Las versiones anteriores a los campos profesionales (hypothesis=null)
 * muestran estados honestos "pendiente", nunca datos inventados.
 */
/** Titulos/parrafos narrativos heredados con la marca «INFERIDO» (prohibida
 *  en UI por decision de Nico, 17-oct): se normalizan al pintar; las tesis
 *  nuevas ya se guardan sin la marca. */
function narrativeTitle(titulo: string): string {
  const fixed = titulo === 'Lo que cambio' ? 'Lo que cambió' : titulo;
  return fixed.replace(/\s*-\s*INFERIDO$/u, '').replace(/\s+INFERIDO$/u, '');
}
function narrativeParagraph(parrafo: string): string {
  return parrafo.replace(/^INFERIDO:\s*/u, '');
}

/** Solo se oculta si es igual o está contenida en el resumen; una hipótesis más larga se conserva entera. */
function hypothesisRepeatsSummary(hypothesis: string | null | undefined, summary: string | null | undefined): boolean {
  const norm = (t: string | null | undefined) => (t ?? '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  const h = norm(hypothesis);
  const s = norm(summary);
  return h.length > 0 && s.length > 0 && s.includes(h);
}

export default function ThesisMemo({
  thesis,
  ticker,
  currency,
  debateBody,
  model,
  liveQuote,
  extraSections = [],
  locale = 'es',
}: {
  /** Cotización junto al precio guardado: 'live' = hoy; 'close' = cierre fechado. */
  liveQuote?: { price: number; kind: 'live' | 'close'; asOf: string | null } | null;
  thesis: ResearchThesis;
  /** Ticker para el debate bull/bear (bloque interactivo de abajo). */
  ticker?: string;
  /** Divisa del listado (CompanyOut.currency). Sin divisa válida los
   *  importes de la tesis salen como NA, nunca en USD asumido. */
  currency?: string | null;
  /** Cuerpo persistido de la seccion thesis_debate (veredicto previo). */
  debateBody?: string | null;
  /** Modelo fundamental no publicable: la tesis no muestra cifras de valoración. */
  model?: { publishable: boolean; status?: string | null } | null;
  /** Secciones específicas de la empresa: van como páginas del memorando. */
  extraSections?: { id: number | string; title: string; body: string }[];
  /** Idioma elegido (por defecto el español de referencia). */
  locale?: Locale;
}) {
  const t = createTranslator(locale);
  const { formatGeneratedDate, formatPercent, formatUserDate } = createFormatters(locale);
  const modelBlocked = !modelIsPublishable(model);
  // Quema de caja es un veredicto (no un hueco): se pinta su bloque propio y no hay cifras de valoración.
  const cashBurn = isCashBurn(thesis.status);
  // Texto y cifras son puertas distintas: el borrador vigente se lee (con
  // su aviso de revisión), pero escenarios y margen exigen la puerta
  // publicable. Antes una sola puerta escondía también el texto útil.
  const hideFigures = cashBurn || !canShowThesisFigures(thesis, model);
  const hideText = cashBurn || !canShowThesisText(thesis, model);
  const withheldReason = modelBlocked ? model?.publishable === false ? t('research.memo.withheldNotPublishable') : t('research.memo.withheldUnverified') : t('research.memo.withheldNotPublished');
  const rawProbabilities = thesis.scenario_probabilities ?? {};
  // Missing provenance stays unknown even against an older backend returning raw margin.
  const knownMargin = thesis.valuation_basis?.margin_of_safety_convention === 'discount_to_value_v1';
  const archivedMargin = thesis.archived_margin_of_safety ?? thesis.margin_of_safety;
  const unknownMargin = !knownMargin && archivedMargin != null;

  // F394: cada tesis se muestra con SU base persistida; sin evidencia no se escala.
  const scenarios = thesisScenarioDisplay(
    {
      bear: thesis.bear_value,
      base: thesis.base_value,
      bull: thesis.bull_value,
      expected: thesis.expected_value,
    },
    thesis.valuation_basis,
    locale,
  );
  // Solo probabilidades que cuadran con valores y esperado de ESTA tabla:
  // las de otro modelo (UBER: ponderaban 144,16 frente a 160,54) se omiten.
  const probabilities = probabilitiesFootToExpected(
    rawProbabilities, scenarios.values, scenarios.values.expected,
  ) ? rawProbabilities : {};
  // Enteros que suman 100 exacto (mayor resto): redondear cada una por
  // su cuenta daba 13+64+24=101.
  const displayProbabilities = displayProbabilitiesPercent(probabilities);
  // La cifra canónica es el esperado si es publicable; si no, el base.
  const expectedFigure = Number(scenarios.values.expected);
  const canonicalIsExpected = Number.isFinite(expectedFigure) && expectedFigure > 0;
  const generatedLabel = formatGeneratedDate(thesis.created_at);
  // Precio de la celda: el guardado al generar; si la tesis no lo trae
  // (N/D habiendo cotización en la cabecera, auditoría 5ab72dc7), la
  // cotización de la ficha, fechada en el pie de la celda (hoy/cierre).
  const storedPrice = typeof thesis.current_price === 'string' ? Number(thesis.current_price) : thesis.current_price;
  const modelPrice = typeof storedPrice === 'number' && Number.isFinite(storedPrice) && storedPrice > 0
    ? storedPrice
    : liveQuote && Number.isFinite(liveQuote.price) && liveQuote.price > 0 ? liveQuote.price : thesis.current_price;
  // Misma regla que ThesisDecisionCard: «precio incompleto» es el rating
  // persistido al generar la tesis; si el memo ya pinta un precio válido
  // (guardado o cotización de la ficha), repetirlo contradice la propia
  // pantalla y alternaba con el veredicto de la tarjeta de decisión.
  const hasModelPrice = typeof modelPrice === 'number' && Number.isFinite(modelPrice) && modelPrice > 0;
  const withheld = thesisIsWithheld(thesis);
  const ratingBadge = cashBurn ? t('researchShared.cashBurn.badge')
    : withheld ? null
    : modelBlocked ? t('research.memo.insufficientData')
    : thesis.rating === 'incomplete_price' && hasModelPrice ? null
    : keyedLabel(t, RATING_KEYS, thesis.rating) ?? enumFallback(thesis.rating);
  const statusBadge = keyedLabel(t, STATUS_KEYS, thesis.status) ?? enumFallback(thesis.status);
  // Capítulos de lectura: títulos/párrafos normalizados y huecos «sin
  // evidencia» degradados fuera del núcleo (nota única de evidencia
  // parcial arriba, sin inventar el dato que falta).
  const narrative = demoteEvidenceGaps(
    (thesis.narrative_sections ?? []).map((section) => ({
      titulo: narrativeTitle(section.titulo),
      parrafos: section.parrafos.map(narrativeParagraph).filter((parrafo) => !isPlaceholderThesisText(parrafo)),
    })),
  );

  return (
    <div className="min-w-0 max-w-full space-y-5 [overflow-wrap:anywhere]">
      {!hideFigures && unknownMargin ? (
        <aside role="note" className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-3 text-sm leading-6 text-gray-300">
          {t('research.memo.archivedMarginNote')}
        </aside>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        {ratingBadge ? <Badge>{ratingBadge}</Badge> : null}
        {/* Estado y rating son ejes distintos, pero su etiqueta puede coincidir
            («datos insuficientes» en ambos): en ese caso se pinta una sola. */}
        {statusBadge !== ratingBadge ? <Badge variant="outline">{statusBadge}</Badge> : null}
        <Badge variant="outline">v{thesis.version}</Badge>
        {generatedLabel ? (
          <span className="text-sm text-gray-400">{t('research.memo.generatedOn', { date: generatedLabel })}</span>
        ) : null}
        {thesis.stale ? (
          <span className="rounded-full border border-gray-700/60 bg-gray-800/40 px-2.5 py-1 text-sm font-medium text-gray-300">
            {t('research.memo.staleData')}
          </span>
        ) : null}
      </div>


      {thesis.valuation_basis?.evidence_degraded === true || (!hideText && narrative.gapCount > 0) ? (
        <p role="status" className="rounded-lg border border-gray-700/60 bg-gray-800/20 px-3 py-2 text-sm text-gray-300">
          {t('research.memo.evidenceDegraded')}
        </p>
      ) : null}

      {withheld ? (
        <p role="status" className="rounded-lg border border-gray-700/60 bg-gray-800/20 px-3 py-2 text-sm text-gray-300">
          {withheldReason}
        </p>
      ) : thesis.status === 'final' ? (
        <p role="status" className="rounded-lg border border-gray-700/60 bg-gray-800/20 px-3 py-2 text-sm text-gray-300">
          {t('research.memo.finalPending')}
        </p>
      ) : thesis.status !== 'published' && thesis.status !== 'approved' && thesis.status !== 'insufficient_data' && !cashBurn ? (
        <p role="status" className="rounded-lg border border-gray-700/60 bg-gray-800/20 px-3 py-2 text-sm text-gray-300">
          {t('research.memo.draftReview')}
        </p>
      ) : null}

      {!withheld && thesis.status === 'insufficient_data' ? (
        <div
          role="status"
          className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-3 text-sm text-gray-300"
        >
          <strong>{t('research.memo.provisionalTitle')}</strong>
          <p className="mt-1">
            {t('research.memo.provisionalBody')}
          </p>
        </div>
      ) : null}

      {!cashBurn && thesis.missing_inputs && thesis.missing_inputs.length > 0 ? (
        <section className="rounded-lg border border-gray-700/60 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-300">
            {t('research.memo.missingTitle')}
          </h3>
          <p className="mt-1 text-xs text-gray-400">
            {t('research.memo.missingBody')}
          </p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-gray-300">
            {thesis.missing_inputs.map((item) => (
              <li key={item}>{frameworkTerm(item, locale) ?? metricLabel(item, locale)}</li>
            ))}
          </ul>
          {ticker ? (
            <div className="mt-3">
              <InferInputsButton
                ticker={ticker}
                locale={locale}
              />
            </div>
          ) : null}
          {ticker && thesis.missing_inputs.some((item) => /wacc/i.test(item)) ? (
            <div className="mt-3">
              <WaccRefreshButton ticker={ticker} />
              <p className="mt-1.5 text-xs leading-5 text-gray-400">{t('research.memo.waccRefreshHint')}</p>
            </div>
          ) : null}
        </section>
      ) : null}

      {/* Conclusión primero (auditoría fa-tesis r5): resumen y escenarios
          (precio del modelo, bear/base/bull, valor esperado y margen) antes que
          la tabla de procedencia y la narrativa larga; en móvil quedaban a
          varias pantallas de scroll. */}
      {cashBurn ? (
        <CashBurnVerdict evidence={cashBurnEvidenceFromThesis(thesis)} headingAs="h3" locale={locale} ticker={ticker ?? ''} />
      ) : hideText ? (
        <aside role="note" className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-3 text-sm leading-6 text-gray-300">
          {generatedLabel ? t('research.memo.withheldArchivedDated', { version: thesis.version, date: generatedLabel, reason: withheldReason }) : t('research.memo.withheldArchivedUndated', { version: thesis.version, reason: withheldReason })}
          {' '}{t('research.memo.withheldArchivedNote')}
        </aside>
      ) : isPlaceholderThesisText(thesis.executive_summary) ? (
        <p role="note" className="text-sm leading-6 text-gray-400">{t('research.thesisWithheld.placeholderState', { version: thesis.version })}</p>
      ) : <p className="text-base leading-7 text-gray-200">{cleanThesisText(thesis.executive_summary)}</p>}

      {cashBurn ? null : (
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
          {t('research.memo.scenarios')}
        </h3>
        {hideFigures ? null : (
          <p className="mb-2 text-xs leading-5 text-gray-500">
            {t('research.fairValueCard.scenariosNote')}
            {ticker ? (
              <>
                {' '}
                <Link className="text-teal-300 underline decoration-gray-700 underline-offset-4 hover:text-teal-200" href={`/research/${encodeURIComponent(ticker)}#valor-justo`}>
                  {t('research.fairValueCard.viewCanonical')}
                </Link>
              </>
            ) : null}
          </p>
        )}
        {hideFigures ? (
          <p className="text-sm text-gray-400">
            {hideText ? t('research.memo.withheldFigures', { reason: withheldReason }) : t('research.thesisDoc.noFigures')}
          </p>
        ) : (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
          {/* El precio guardado es el que usó el modelo al generar la versión,
              no la cotización de hoy; la fecha solo si quedó persistida. */}
          <ScenarioCell formatPercent={formatPercent}
            locale={locale}
            label={t('research.memo.modelPrice')}
            value={modelPrice}
            currency={currency}
            caption={[
              thesis.valuation_basis?.price_as_of ? t('research.memo.quoteAsOf', { date: formatUserDate(thesis.valuation_basis.price_as_of) }) : null,
              liveQuoteCaption(liveQuote, currency, locale, t, formatUserDate),
            ].filter(Boolean).join(' · ') || null}
          />
          {/* Misma etiqueta canónica que ficha/cartera: bajista/base/alcista
              y el destacado en la cifra que manda (el esperado; el base solo
              cuando no hay esperado, como en la lectura canónica). Antes el
              memo destacaba el Base y rotulaba Bear/Bull en inglés: parecía
              que el valor justo era el escenario base. */}
          <ScenarioCell formatPercent={formatPercent} locale={locale} label={`${t('research.ficha.bear')}${scenarios.label}`} value={scenarios.values.bear} currency={currency} probability={displayProbabilities ? displayProbabilities.bear / 100 : probabilities['bear']} glossaryKey="bear" />
          <ScenarioCell formatPercent={formatPercent} locale={locale} label={`${t('research.ficha.base')}${scenarios.label}`} value={scenarios.values.base} currency={currency} probability={displayProbabilities ? displayProbabilities.base / 100 : probabilities['base']} highlight={!canonicalIsExpected} glossaryKey="base" />
          <ScenarioCell formatPercent={formatPercent} locale={locale} label={`${t('research.ficha.bull')}${scenarios.label}`} value={scenarios.values.bull} currency={currency} probability={displayProbabilities ? displayProbabilities.bull / 100 : probabilities['bull']} glossaryKey="bull" />
          <ScenarioCell formatPercent={formatPercent} locale={locale} label={`${t('research.memo.expectedValue')}${scenarios.label}`} value={scenarios.values.expected} currency={currency} highlight={canonicalIsExpected} />
          <div className="rounded-lg border border-gray-800 bg-black/20 p-3">
            <div className="text-xs uppercase text-gray-500">
              <GlossaryTerm k="margen_seguridad" icon={false}>
                {unknownMargin ? t('research.memo.archivedMargin') : t('research.memo.marginOfSafety')}
              </GlossaryTerm>
            </div>
            <div className="mt-1 text-base font-semibold text-gray-100">
              {marginOfSafetyDisplay(knownMargin ? thesis.margin_of_safety : archivedMargin, thesis.base_value, locale)}
            </div>
            <div className="mt-0.5 text-xs text-gray-500">
              {unknownMargin ? t('research.memo.marginUnverified') : knownMargin ? t('research.memo.marginFormula') : t('research.memo.marginNone')}
            </div>
          </div>
        </div>
        )}
        {hideFigures ? null : <p className="mt-2 text-xs leading-5 text-gray-500">{t('research.memo.probabilitySource')}</p>}
        {hideFigures ? null : <ScenarioAssumptions />}
      </section>
      )}

      {/* Decisión y riesgos arriba: catalizadores e invalidación justo
          tras resumen y escenarios, antes de la narrativa larga. En
          móvil quedaban tras procedencia, scores y capítulos. */}
      {!hideText ? <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-lg border border-gray-800 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
            {t('research.memo.catalysts')}
          </h3>
          {/* Misma verdad de fecha que la tarjeta de decisión: un
              catalizador pasado es historia, no un próximo catalizador
              (MSFT, auditoría 15-dic-2026). Sin próximos, se dice. */}
          {upcomingCatalysts(thesis.catalysts).length > 0 ? (
            <ul className="mt-2 space-y-2 text-base leading-7 text-gray-200">
              {upcomingCatalysts(thesis.catalysts).map((catalyst, index) => (
                <li key={index} className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-medium text-gray-200">{catalyst.label ? thesisCatalystLabel(catalyst.label, locale, t) : t('research.memo.catalyst')}</span>
                  {catalyst.date ? (
                    <span className="text-gray-400">
                      · {catalyst.date}
                      {catalyst.time && Object.hasOwn(CATALYST_TIME_KEYS, catalyst.time) ? ` ${t(CATALYST_TIME_KEYS[catalyst.time])}` : ''}
                      {(catalyst as { estimated?: boolean }).estimated === true ? ` · ${t('research.memo.estimated')}` : ''}
                    </span>
                  ) : null}
                  {catalyst.eps_forecast !== undefined ? (
                    <span className="text-gray-500">· {t('research.memo.epsEstimate')} {thesisEps(catalyst.eps_forecast, locale)}</span>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-base leading-7 text-gray-400">
              {t('research.memo.noCatalysts')}
            </p>
          )}
        </section>

        <section className="rounded-lg border border-red-900/50 bg-red-950/10 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-red-300">
            {t('research.memo.invalidation')}
          </h3>
          {thesis.invalidation_criteria && thesis.invalidation_criteria.length > 0 ? (
            <ul className="mt-2 list-disc space-y-1.5 pl-5 text-base leading-7 text-gray-200">
              {thesis.invalidation_criteria.map((criterion, index) => (
                <li key={index}>{criterion}</li>
              ))}
            </ul>
          ) : (
            null
          )}
          {ticker ? (
            <ThesisInvalidationRulesForm
              ticker={ticker}
              initialRules={coerceInvalidationRules(thesis.invalidation_rules)}
            />
          ) : null}
        </section>
      </div> : null}

      {!hideText && narrative.sections.length > 0 ? (
        <section
          aria-label={t('research.memo.narrative')}
          className="rounded-lg border border-gray-800 bg-gray-900/40 p-4"
        >
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
            {t('research.memo.narrative')}
          </h3>
          <div className="mt-2">
            <ThesisNarrativePager sections={narrative.sections} />
          </div>
        </section>
      ) : null}

      {hideText || !thesis.hypothesis?.trim() || isPlaceholderThesisText(thesis.hypothesis) || hypothesisRepeatsSummary(thesis.hypothesis, thesis.executive_summary) ? null : (
  <section className="rounded-lg border border-teal-900/60 bg-teal-950/10 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-teal-300">{t('research.memo.hypothesis')}</h3>
          <p className="mt-2 text-base leading-7 text-gray-200">
            {cleanThesisText(thesis.hypothesis)}
          </p>
        </section>
      )}

      {thesis.inputs_provenance && thesis.inputs_provenance.length > 0 ? (
        <section className="rounded-lg border border-gray-800 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
            {t('research.memo.provenanceTitle')}
          </h3>
          <div className="mt-3 space-y-4">
            {PROVENANCE_GROUPS.map((group) => {
              const rows = (thesis.inputs_provenance ?? []).filter(
                (item) => provenanceGroup(item.label as string | undefined, isVerifiedOficial(item)) === group.key,
              );
              if (rows.length === 0) return null;
              return (
                <div key={group.key}>
                  <h4 className="text-xs font-semibold uppercase tracking-wide text-gray-500">{t(group.titleKey)}</h4>
                  <dl className="mt-1 divide-y divide-gray-800/70">
                    {rows.map((item) => {
                      const urls = provenanceUrls(item);
                      const basis = provenanceBasis(item.base_inferencia ?? item.method, locale);
                      return (
                        <div key={item.key} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 py-2 text-base">
                          <dt className="text-gray-300">{capitalizeLabel(metricLabel(item.key, locale))}{item.key === 'fcf_margin' ? (item.label === 'derivado' ? ` ${t('research.memo.fcfNormalized')}` : item.label === 'dato' ? ` ${t('research.memo.fcfReported')}` : '') : ''}</dt>
                          <dd className="ml-auto font-medium tabular-nums text-gray-100">{formatProvenanceValue(item.value, item.unit, locale)}</dd>
                          <dd className="basis-full text-sm leading-6 text-gray-400">
                            {basis ?? t('research.memo.basisUndocumented')}
                            {urls.map((url, index) => (
                              <a
                                key={url}
                                href={url}
                                target="_blank"
                                rel="noopener noreferrer"
                                aria-label={t('research.memo.sourceN', { n: index + 1 })}
                                className="ml-1 inline-flex min-h-11 min-w-11 items-center justify-center whitespace-nowrap text-teal-400 underline"
                              >
                                [{index + 1}]
                              </a>
                            ))}
                          </dd>
                        </div>
                      );
                    })}
                  </dl>
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {ticker ? <ThesisHumanInputForm ticker={ticker} /> : null}


      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
          {t('research.memo.evidenceQuality')}
        </h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <ScoreBar label={t('research.memo.dataConfidence')} value={thesis.data_confidence_score} legend={t('research.memo.scaleHigherBetter')} />
          <ScoreBar label={t('research.memo.sourceCoverage')} value={thesis.source_coverage_score} legend={t('research.memo.scaleHigherBetter')} />
          <ScoreBar label={t('research.memo.redTeam')} value={thesis.red_team_score} legend={t('research.memo.scaleHigherBetter')} />
          <ScoreBar label={t('research.memo.valuationRisk')} value={thesis.valuation_risk_score} scale="risk" legend={t('research.memo.scaleHigherWorse')} />
        </div>
      </section>

      {!hideText && ticker ? <ThesisArgumentChecks ticker={ticker} /> : null}

      {!hideText ? <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
          {t('research.memo.debate')}
        </h3>
        {ticker ? (
          <ThesisDebatePanel ticker={ticker} thesisVersionId={thesis.id} initialVerdict={debateBody ?? null} />
        ) : (
          <p className="text-sm text-gray-500">
            {t('research.memo.debateNoTicker')}
          </p>
        )}
      </section> : null}

      {!hideText ? <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
          {t('research.memo.fullMemo')}
        </h3>
        <ThesisMarkdownPager
          pages={[
            ...splitMemoPages(thesis.thesis_markdown),
            ...extraSections
              .filter((section) => section.body?.trim())
              .map((section) => ({ id: `s${section.id}`, title: section.title, body: `## ${section.title}\n\n${section.body}` })),
          ]}
        />
      </section> : null}
    </div>
  );
}
