import { Badge } from '@/components/ui/badge';
import { Panel } from '@/components/ui/panel';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import type { TranslationKey } from '@/lib/i18n/t';
import type { TranslateFn } from '@/lib/i18n/translate';
import { lookupResearchLabel } from '@/lib/research/label-lookup';
import {
    isInferredCatalyst,
    summarizeDefensibility,
    type DefensibilityCatalyst,
} from '@/lib/research/defensibility';
import { invalidationRuleViews } from '@/lib/research/thesis-invalidation-rules';
import { thesisCatalystLabel, upcomingCatalysts } from '@/lib/research/catalyst-label';
import { metricLabel } from '@/lib/research/metric-labels';
import { boundedSafetyMargin, plausibleSafetyMargin } from '@/lib/research/valuation-summary';
import { thesisIsWithheld } from '@/lib/research/thesis-publication';

type Catalyst = DefensibilityCatalyst;

export type DefensibilityThesis = {
    version?: number | null;
    status?: string | null;
    rating?: string | null;
    expected_value?: number | string | null;
    margin_of_safety?: number | string | null;
    current_price?: number | string | null;
    source_coverage_score?: number | null;
    created_at?: string | null;
    missing_inputs?: string[] | null;
    valuation_withheld_reason?: string | null;
    margin_of_safety_status?: string | null;
    catalysts?: unknown[] | null;
    invalidation_rules?: unknown[] | null;
    valuation_basis?: {
        valuation_publishable?: boolean | null;
        invalidation_rules_origin?: string | null;
        insufficient_signature?: { missing_inputs?: string[] | null } | null;
        value_currency?: string | null;
    } | null;
};

function asCatalysts(raw: unknown[] | null | undefined): Catalyst[] {
    return (raw ?? []).filter((item): item is Catalyst => Boolean(item) && typeof item === 'object');
}

// Fuentes de catalizador: el backend emite claves internas
// («earnings_calendar», «official_catalyst»); en la interfaz se muestran
// con su etiqueta legible. Fuentes desconocidas se muestran tal cual.
const CATALYST_SOURCE_KEYS: Record<string, TranslationKey> = {
    earnings_calendar: 'research.defensibility.sourceEarningsCalendar',
    official_catalyst: 'research.defensibility.sourceOfficialCatalyst',
    sec_filing_cadence: 'research.defensibility.sourceSecFilingCadence',
    financial_facts_filing_cadence: 'research.defensibility.sourceSecFilingCadence',
    earnings_cadence: 'research.defensibility.sourceEarningsCadence',
    dividend_calendar: 'research.defensibility.sourceDividendCalendar',
    dividend_cadence: 'research.defensibility.sourceDividendCadence',
    ir_announcement: 'research.defensibility.sourceIrAnnouncement',
    usaspending: 'research.defensibility.sourceUsaspending',
};

function sourceLabel(source: string | null | undefined, t: TranslateFn): string {
    if (!source) return '—';
    const key = lookupResearchLabel(CATALYST_SOURCE_KEYS, source);
    // Fuente desconocida: etiqueta i18n genérica; nunca el código interno
    // humanizado (inglés/snake_case) como texto visible.
    return key ? t(key) : t('labels.eventTypes.unknown');
}

function numeric(value: number | string | null | undefined): number | null {
    if (value === null || value === undefined || value === '') return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
}

/**
 * «¿Por qué esta decisión es defendible?»: une veredicto, valoración,
 * catalizadores (real vs inferido), reglas de invalidación, evidencia y datos
 * que faltan. Cada catalizador muestra fuente y fecha; lo inferido se marca.
 */
export async function DecisionDefensibilityPanel({
    thesis,
    claimsCount,
    currency,
    ratingLabel,
    statusLabel,
    modelPublishable,
}: {
    thesis: DefensibilityThesis;
    claimsCount: number;
    currency: string;
    ratingLabel: string;
    statusLabel: string;
    modelPublishable?: boolean | null;
}) {
    const [t, f, locale] = await Promise.all([getT(), getFormat(), getLocale()]);
    // Solo próximos (misma verdad que ThesisMemo/DecisionCard): un
    // catalizador de jul/abr 2026 leído en diciembre es historia, no un
    // catalizador real/inferido vigente (ASTS, auditoría 15-dic-2026).
    const catalysts = upcomingCatalysts(asCatalysts(thesis.catalysts));
    const publishable = thesis.valuation_basis?.valuation_publishable ?? modelPublishable ?? null;
    const { real, inferred, verdict } = summarizeDefensibility(catalysts, publishable);
    // Todas, localizadas: cortar a 3 en silencio escondía justo el criterio
    // que invalida la decisión (máx. 20 en backend, normalmente pocas).
    const withheld = thesisIsWithheld(thesis);
    const rules = invalidationRuleViews(thesis.invalidation_rules, locale);
    const rulesByUser = thesis.valuation_basis?.invalidation_rules_origin === 'user';
    const missing =
        thesis.missing_inputs ??
        thesis.valuation_basis?.insufficient_signature?.missing_inputs ??
        [];
    const expected = numeric(thesis.expected_value);
    const margin = plausibleSafetyMargin(numeric(thesis.margin_of_safety));
    const coverage = numeric(thesis.source_coverage_score);
    // Claves literales (no plantillas): check-i18n solo ve usos escritos al completo.
    const verdictLabel = verdict === 'strong' ? t('research.defensibility.strong') : verdict === 'partial' ? t('research.defensibility.partial') : t('research.defensibility.weak');
    const verdictDetail = verdict === 'strong' ? t('research.defensibility.strongDetail') : verdict === 'partial' ? t('research.defensibility.partialDetail') : t('research.defensibility.weakDetail');
    const verdictTone =
        verdict === 'strong'
            ? 'border-teal-700/70 bg-teal-950/20 text-teal-200'
            : verdict === 'partial'
              ? 'border-gray-700/70 bg-gray-800/20 text-gray-300'
              : 'border-red-900/70 bg-red-950/20 text-red-200';

    const catalystRow = (item: Catalyst, index: number) => {
        const inferredItem = isInferredCatalyst(item);
        const date = item.date ? f.formatDate(item.date) : t('research.defensibility.noneDeclared');
        return (
            <li key={`${item.label}-${item.date}-${index}`} className="flex flex-col gap-1 border-t border-gray-800/70 py-2 first:border-t-0 first:pt-0">
                <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={inferredItem ? 'neutral' : 'outline'} className={inferredItem ? '' : 'border-teal-800/70 text-teal-200'}>
                        {t(inferredItem ? 'research.defensibility.inferred' : 'research.defensibility.official')}
                    </Badge>
                    <span className="min-w-0 flex-1 text-sm text-gray-200">{item.label ? thesisCatalystLabel(item.label, locale, t) : '—'}</span>
                </div>
                <p className="text-xs text-gray-400">
                    {t('research.defensibility.date')}: <span className="tabular-nums text-gray-300">{date}</span>
                    {' · '}
                    {t('research.defensibility.source')}: <span className="text-gray-300">{sourceLabel(item.source, t)}</span>
                    {!inferredItem && item.confirmed === true ? ` · ${t('research.defensibility.confirmed')}` : ''}
                </p>
            </li>
        );
    };

    return (
        <Panel
            className="scroll-mt-24"
            data-testid="decision-defensibility"
            description={t('research.defensibility.subtitle')}
            title={t('research.defensibility.title')}
        >
            <div className={`rounded-xl border p-4 ${verdictTone}`}>
                <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="outline" className="border-current text-current">
                        {verdictLabel}
                    </Badge>
                    <span className="text-sm">
                        {verdictDetail}
                    </span>
                </div>
            </div>

            <dl className="mt-4 grid gap-3 sm:grid-cols-2">
                <div className="rounded-lg border border-gray-800 bg-surface-2/40 p-3">
                    <dt className="text-xs uppercase tracking-wide text-gray-500">{t('research.defensibility.decision')}</dt>
                    <dd className="mt-1 text-sm text-gray-200">
                        {ratingLabel}
                        {expected !== null ? ` · ${f.formatPrice(expected, currency)}` : ''}
                        {margin !== null ? ` · ${boundedSafetyMargin(margin).capped ? '≤ ' : ''}${f.formatPercent(boundedSafetyMargin(margin).value)}` : ''}
                    </dd>
                </div>
                <div className="rounded-lg border border-gray-800 bg-surface-2/40 p-3">
                    <dt className="text-xs uppercase tracking-wide text-gray-500">{t('research.defensibility.evidence')}</dt>
                    <dd className="mt-1 text-sm text-gray-200">
                        {t('research.defensibility.claims', { count: claimsCount })}
                        {coverage !== null ? ` · ${t('research.defensibility.coverage', { score: f.formatNumber(coverage, { maximumFractionDigits: 0 }) })}` : ''}
                    </dd>
                    <dd className="mt-1 text-xs text-gray-400">
                        {t('research.defensibility.lastVersion', {
                            version: thesis.version ?? '—',
                            status: statusLabel,
                            date: thesis.created_at ? f.formatDate(thesis.created_at) : '—',
                        })}
                    </dd>
                </div>
            </dl>

            <div className="mt-4 grid gap-4 lg:grid-cols-2">
                <section aria-label={t('research.defensibility.catalystsReal')}>
                    <h3 className="text-sm font-semibold text-gray-100">
                        {t('research.defensibility.catalystsReal')} <span className="text-gray-400">({real.length})</span>
                    </h3>
                    {real.length ? (
                        <ul className="mt-2">{real.slice(0, 4).map(catalystRow)}</ul>
                    ) : (
                        <p className="mt-2 text-sm text-gray-400">{t('research.defensibility.noCatalysts')}</p>
                    )}
                </section>
                <section aria-label={t('research.defensibility.catalystsInferred')}>
                    <h3 className="text-sm font-semibold text-gray-100">
                        {t('research.defensibility.catalystsInferred')} <span className="text-gray-400">({inferred.length})</span>
                    </h3>
                    {inferred.length ? (
                        <ul className="mt-2">{inferred.slice(0, 3).map(catalystRow)}</ul>
                    ) : (
                        <p className="mt-2 text-sm text-gray-400">{t('research.defensibility.noCatalysts')}</p>
                    )}
                </section>
            </div>

            <div className="mt-4 grid gap-4 lg:grid-cols-2">
                <section>
                    <h3 className="text-sm font-semibold text-gray-100">
                        {t('research.defensibility.invalidationRules')}{withheld ? null : <span className="text-gray-400"> ({rules.length})</span>}
                        {rulesByUser && rules.length ? (
                            <Badge variant="outline" className="ml-2 border-teal-800/70 text-teal-200">{t('research.defensibility.rulesByUser')}</Badge>
                        ) : null}
                    </h3>
                    {rules.length ? (
                        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-gray-300">
                            {rules.map((rule, index) => (
                                <li key={`${rule.label}-${index}`}>
                                    <span className="tabular-nums">{rule.label}</span>
                                    {rule.description ? <span className="block text-xs text-gray-400">{rule.description}</span> : null}
                                </li>
                            ))}
                        </ul>
                    ) : withheld ? (
                        <p className="mt-2 text-sm text-gray-400">{t('research.memo.withheldNotPublishable')}</p>
                    ) : (
                        <p className="mt-2 text-sm text-gray-400">{t('research.defensibility.noRules')}</p>
                    )}
                </section>
                <section>
                    <h3 className="text-sm font-semibold text-gray-100">{t('research.defensibility.missingData')}</h3>
                    {missing.length ? (
                        <ul className="mt-2 flex flex-wrap gap-2">
                            {missing.map((item) => <li key={item}><Badge variant="neutral">{metricLabel(item, locale)}</Badge></li>)}
                        </ul>
                    ) : withheld ? (
                        <p className="mt-2 text-sm text-gray-400">{t('research.memo.withheldNotPublishable')}</p>
                    ) : (
                        <p className="mt-2 text-sm text-gray-400">{t('research.defensibility.noneDeclared')}</p>
                    )}
                </section>
            </div>

            <p className="mt-4 border-t border-gray-800 pt-3 text-xs leading-5 text-gray-500">
                {t('research.defensibility.note')}
            </p>
        </Panel>
    );
}
