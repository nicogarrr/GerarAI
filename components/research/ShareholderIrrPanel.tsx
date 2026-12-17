import { formatPercent } from '@/lib/format';
import { isIrrCurrencyUnit } from '@/lib/research/irr-currency-contract';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import {
  IRR_SCENARIOS,
  formatPct,
  formatPlain,
  irrScenarioKey,
  irrStatusKey,
  type ShareholderIrrResponse,
} from '@/lib/research/shareholder-irr';
import { crossEngineReconciliation } from '@/lib/research/valuation-calibration';
import {
  displayProbabilitiesPercent,
  probabilitiesFootToExpected,
} from '@/lib/research/scenario-probabilities';

/**
 * Valoracion por TIR del accionista (GET /api/companies/{ticker}/shareholder-irr).
 * Valor ponderado por probabilidad como cifra oficial de este motor, valor
 * por accion de cada escenario, TIR base a 10 anos y tabla de sensibilidad
 * (crecimiento organico x multiplo de salida). Si el motor no puede valorar,
 * se declara el estado con su motivo y no se pinta ninguna cifra.
 */
/** Convenciones fijas del motor TIR (shareholder_irr_rules.PROBABILITY_SETS):
 *  se nombran para que no se confundan con los pesos del modelo/tesis. */
const PROBABILITY_CHOICE_KEYS: Record<string, 'research.shareholderIrr.probabilityChoice.simetrico' | 'research.shareholderIrr.probabilityChoice.uniforme' | 'research.shareholderIrr.probabilityChoice.sesgo_bajista' | 'research.shareholderIrr.probabilityChoice.sesgo_alcista'> = {
  simetrico: 'research.shareholderIrr.probabilityChoice.simetrico',
  uniforme: 'research.shareholderIrr.probabilityChoice.uniforme',
  sesgo_bajista: 'research.shareholderIrr.probabilityChoice.sesgo_bajista',
  sesgo_alcista: 'research.shareholderIrr.probabilityChoice.sesgo_alcista',
};

const CROSS_ENGINE_KEYS: Record<'aligned' | 'review' | 'conflict',
  'research.shareholderIrr.crossEngine.aligned' | 'research.shareholderIrr.crossEngine.review' | 'research.shareholderIrr.crossEngine.conflict'> = {
  aligned: 'research.shareholderIrr.crossEngine.aligned',
  review: 'research.shareholderIrr.crossEngine.review',
  conflict: 'research.shareholderIrr.crossEngine.conflict',
};

export type IrrCanonicalFairValue = {
  value: number | null;
  currency?: string | null;
  share_basis?: 'ordinary_share' | 'adr' | null;
  label?: string | null;
  publishable?: boolean;
  stale?: boolean;
  reason?: string | null;
} | null;

export function ShareholderIrrPanel({ data, locale = DEFAULT_LOCALE, canonicalFairValue = null }: { data: ShareholderIrrResponse | null; locale?: Locale; canonicalFairValue?: IrrCanonicalFairValue }) {
  const t = createTranslator(locale);
  if (!data) {
    return <p className="text-sm text-gray-400">{t('research.shareholderIrr.noData')}</p>;
  }
  if (data.status !== 'ok') {
    return (
      <div>
        <p className="text-sm text-gray-400">
          {t(irrStatusKey(data.status))}
          {data.reason ? `: ${data.reason}` : ''}
        </p>
      </div>
    );
  }
  const sensitivity = data.sensitivity;
  // Probabilidades visibles: enteros que suman 100 exacto (uniforme 1/3
  // pintaba 33,33 % x3 = 99,99 %) y solo si Σ p·valor reproduce el
  // ponderado publicado; si no cuadra (corrida antigua), se omiten.
  const probabilitiesFoot = probabilitiesFootToExpected(
    data.probabilities?.values,
    data.value_per_share,
    data.weighted_value_per_share,
  );
  const shownProbabilities = probabilitiesFoot
    ? displayProbabilitiesPercent(data.probabilities?.values)
    : null;
  // Puente con el valor justo canónico: una sola cifra oficial en la
  // ficha; este motor es lectura de escenarios, no un rival sin rotular.
  const irrCurrency = data.starting_point?.currency ?? null;
  const canonicalCurrency = canonicalFairValue?.currency ?? null;
  const irrBasis = data.starting_point?.share_basis;
  const sameBasis = (irrBasis === 'adr' || irrBasis === 'ordinary_share') && irrBasis === canonicalFairValue?.share_basis;
  // Coherencia TIR: una TIR sin precio de entrada ni valor terminal
  // visibles no se puede auditar (salía 20,9 % con terminal/entrada N/D en
  // otra superficie). Entrada y terminal viajan en el payload; si faltan o
  // no son positivos, la TIR se declara N/D en vez de pintarse huérfana.
  const entryPrice = data.starting_point?.price;
  const terminalPrice = data.scenarios?.base?.horizons?.['10']?.exit_price;
  const hasIrrBasis = typeof entryPrice === 'number' && Number.isFinite(entryPrice) && entryPrice > 0
    && typeof terminalPrice === 'number' && Number.isFinite(terminalPrice) && terminalPrice > 0;
  const shownIrr = hasIrrBasis ? data.base_irr_10 : null;
  // Ponderado oficial de este motor solo si cuadra: escenarios ×
  // probabilidades reproducen el publicado, o la reconciliación del backend
  // lo declara oficial con la misma cifra. Un ponderado de otra corrida
  // junto a estos escenarios no se pinta como cifra oficial.
  const reconciliationOfficial = data.reconciliation?.official_fair_value;
  const weightedVerified = probabilitiesFoot
    || (typeof reconciliationOfficial === 'number' && Number.isFinite(reconciliationOfficial)
      && typeof data.weighted_value_per_share === 'number'
      && Math.abs(reconciliationOfficial - data.weighted_value_per_share) <= 1e-6 * Math.max(1, Math.abs(reconciliationOfficial)));
  const shownWeighted = weightedVerified ? data.weighted_value_per_share : null;
  const showsMoney = shownWeighted != null || hasIrrBasis ||
    IRR_SCENARIOS.some((key) => Number.isFinite(data.value_per_share?.[key]));
  const hasIrrCurrency = isIrrCurrencyUnit(irrCurrency);
  const amountCurrency = hasIrrCurrency ? irrCurrency : t('research.shareholderIrr.currencyUnverified');
  const amountBasis = irrBasis === 'adr' ? t('research.ficha.dcfReconciliationPerAdr')
    : irrBasis === 'ordinary_share' ? t('research.ficha.dcfReconciliationPerShare')
      : t('research.shareholderIrr.shareBasisUnverified');
  const weightedTitle = irrBasis === 'adr' ? t('research.shareholderIrr.weightedAdr')
    : irrBasis === 'ordinary_share' ? t('research.shareholderIrr.weighted')
      : t('research.shareholderIrr.weightedBasisUnverified');
  const canonicalPublishable = Boolean(canonicalFairValue?.value && canonicalFairValue.publishable && !canonicalFairValue.stale);
  // Solo una canónica publicable y fresca es el comparador oficial: una
  // orientativa/bloqueada o caducada no puede salir a la vez como «sin
  // valor justo canónico publicable» (nota de abajo) y como «valor justo
  // canónico ... manda el canónico» en la reconciliación entre motores.
  // Sin canónica publicable no hay brecha que declarar; el ponderado TIR
  // queda como lectura de este motor, rotulada no oficial.
  const crossEngine = crossEngineReconciliation({
    canonicalValue: canonicalPublishable ? canonicalFairValue?.value : null,
    secondaryValue: shownWeighted,
    sameCurrencyAndBasis: sameBasis && hasIrrCurrency && irrCurrency === canonicalCurrency,
  });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-sm text-gray-200" data-testid="irr-weighted-title">{weightedTitle}</span>
        <span className="text-xl tabular-nums text-teal-300">{formatPlain(shownWeighted, locale)}</span>
      </div>
      {showsMoney ? (
        <p className="text-sm leading-5 text-gray-300" data-testid="irr-amount-units">
          {t('research.shareholderIrr.amountUnits', { currency: amountCurrency, basis: amountBasis })}
        </p>
      ) : null}
      <p className="text-xs leading-5 text-gray-500" data-testid="irr-weighted-note">
        {t('research.shareholderIrr.weightedNote')}
      </p>
      {!weightedVerified && data.weighted_value_per_share !== null && data.weighted_value_per_share !== undefined ? (
        <p className="text-xs leading-5 text-gray-300" data-testid="irr-weighted-unverified">
          {t('research.shareholderIrr.weightedUnverified')}
        </p>
      ) : null}
      {canonicalFairValue && !canonicalPublishable ? (
        <p className="text-xs leading-5 text-gray-300" data-testid="irr-canonical-blocked">
          {t('research.shareholderIrr.canonicalBlocked')}
          {canonicalFairValue.reason ? <> {canonicalFairValue.reason}</> : null}
        </p>
      ) : null}
      {crossEngine.state !== 'unknown' && canonicalFairValue?.value ? (
        <p
          className={`text-xs leading-5 ${crossEngine.state === 'conflict' ? 'text-gray-200' : 'text-gray-400'}`}
          data-testid="irr-cross-engine-reconciliation"
          data-state={crossEngine.state}
        >
          {t(CROSS_ENGINE_KEYS[crossEngine.state], {
            canonical: formatPlain(canonicalFairValue.value, locale),
            weighted: formatPlain(shownWeighted, locale),
            gap: formatPct((crossEngine.gap ?? 0) * 100, locale),
          })}
        </p>
      ) : null}
      {data.value_per_share ? (
        <ul className="space-y-2">
          {IRR_SCENARIOS.map((scenario) => (
            <li key={scenario} className="flex items-center justify-between gap-3 rounded-lg border border-gray-800 p-3">
              <span className="text-sm text-gray-200">
                {t(irrScenarioKey(scenario))}
                {shownProbabilities ? (
                  <span className="text-gray-400"> · {t('research.shareholderIrr.probability', { pct: formatPercent(shownProbabilities[scenario], { fromRatio: false, digits: 0 }, undefined, locale) })}</span>
                ) : null}
              </span>
              <span className="shrink-0 text-sm tabular-nums text-gray-100">{formatPlain(data.value_per_share?.[scenario], locale)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {data.probabilities?.choice ? (
        <p className="text-xs leading-5 text-gray-500" data-testid="irr-probability-source">
          {t('research.shareholderIrr.probabilitySource', { choice: PROBABILITY_CHOICE_KEYS[data.probabilities.choice] ? t(PROBABILITY_CHOICE_KEYS[data.probabilities.choice]) : data.probabilities.choice })}
        </p>
      ) : null}
      <p className="text-sm text-gray-300" data-testid="irr-basis">
        {t('research.shareholderIrr.irr10', { entry: formatPlain(hasIrrBasis ? entryPrice : null, locale), terminal: formatPlain(hasIrrBasis ? terminalPrice : null, locale) })}: {shownIrr !== null && shownIrr !== undefined ? formatPct(shownIrr * 100, locale) : t('research.shareholderIrr.notAvailable')}
        {data.discount_rate !== null && data.discount_rate !== undefined ? (
          <span className="text-gray-400"> · {t('research.shareholderIrr.discountRate', { rate: formatPct(data.discount_rate * 100, locale) })}</span>
        ) : null}
      </p>
      {sensitivity && sensitivity.growths.length > 0 && sensitivity.multiples.length > 0 && !hasIrrBasis ? (
        <p className="text-sm text-gray-400" data-testid="irr-sensitivity-no-basis">
          {t('research.shareholderIrr.sensitivityNoBasis')}
        </p>
      ) : null}
      {sensitivity && sensitivity.growths.length > 0 && sensitivity.multiples.length > 0 && hasIrrBasis ? (
        <div>
          <p className="text-sm font-medium text-gray-200">{t('research.shareholderIrr.sensitivity')}</p>
          <div className="mt-2 scroll-affordance-x overflow-x-auto" role="region" aria-label={t('research.shareholderIrr.sensitivity')} tabIndex={0}>
            <table className="w-full min-w-[480px] text-left text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-500">
                  <th className="sticky left-0 bg-gray-900 py-2 pr-4" scope="col">{t('research.shareholderIrr.growth')} \ {t('research.shareholderIrr.multiple')}</th>
                  {sensitivity.multiples.map((multiple) => (
                    <th className="whitespace-nowrap px-3 py-2 text-right" key={multiple} scope="col">{formatPlain(multiple, locale, 1)}x</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sensitivity.growths.map((growth, rowIndex) => (
                  <tr className="border-b border-gray-900" key={growth}>
                    <th className="sticky left-0 bg-gray-900 py-2 pr-4 text-left font-normal tabular-nums text-gray-200" scope="row">{formatPct(growth * 100, locale)}</th>
                    {sensitivity.multiples.map((multiple, colIndex) => {
                      const irr = sensitivity.irr[rowIndex]?.[colIndex] ?? null;
                      return (
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300" key={multiple}>
                          {irr !== null ? formatPct(irr * 100, locale) : t('research.shareholderIrr.notAvailable')}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
      {data.warnings && data.warnings.length > 0 ? (
        <div>
          <p className="text-sm font-medium text-gray-200">{t('research.shareholderIrr.warnings')}</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5 text-gray-400/80">
            {data.warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {data.method?.chosen ? (
        <p className="text-xs text-gray-400">{t('research.shareholderIrr.method')}: {data.method.chosen}</p>
      ) : null}
    </div>
  );
}
