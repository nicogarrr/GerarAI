'use client';

import { usePrivateViewCache } from '@/components/PrivateViewCacheScope';

import { useEffect } from 'react';
import Link from 'next/link';
import { Crosshair, Landmark, PiggyBank, Target } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/empty-state';
import { RecordDetail, RecordList, type DataRecord } from '@/components/data/RecordViews';
import { getPlan, getPlanContributions, getPlanDrift } from '@/lib/actions/plan.actions';
import PlanSetupButton from '@/components/plan/PlanSetupButton';
import ContributionSplitCard from '@/components/plan/ContributionSplitCard';
import PlanContributionButton from '@/components/plan/PlanContributionButton';
import DeleteContributionButton from '@/components/plan/DeleteContributionButton';
import { StaleDataBanner } from '@/components/ui/stale-data-banner';
import { writeCachedPlan } from '@/lib/plan/plan-cache';
import type { ContributionSplit } from '@/lib/plan/contribution-split';
import { etiquetaSector } from '@/lib/labels';
import { useLocale, useFormat, useT } from '@/lib/i18n/client';

interface PlanViewProps {
    initialPlan: DataRecord | null;
    initialContributions: DataRecord[];
    initialDrift: DataRecord | null;
    /** Reparto de la aportación de este mes por nivel DCA (null = no disponible). */
    initialSplit?: ContributionSplit | null;
    /** Capability del backend para el alta: sin plan, getPlan la normaliza a null. */
    currencyContractEnabled?: boolean;
    /**
     * Fecha de la copia guardada que se está enseñando (null = dato fresco).
     * En modo guardado la vista es de solo lectura: sin altas, ediciones ni
     * borrados, que necesitan el motor.
     */
    staleAt?: string | null;
    /** Usuario dueño de la copia guardada; sin él no se escribe nada. */
    cacheUserId?: string | null;
}

const BASE_HIDDEN_PLAN_KEYS = ['id', 'plan_exists', 'currency_contract_enabled', 'monthly_currency_recorded', 'monthly_contribution_currency', 'expected_basis', 'expected_conversion_complete'];
/** Campos que solo explican conversiones de divisa. */
const FX_DETAIL_KEYS = ['expected_contributions_converted_base', 'expected_missing_fx', 'expected_periods', 'actual_contributions_converted_base', 'contributions_complete', 'contributions_missing_fx'];

/**
 * Sin ninguna conversión pendiente (cuota en la divisa base o sin divisa, y
 * todas las aportaciones con tipo de cambio) los campos «convertidas (parcial
 * si…)», «cuotas sin tipo de cambio: —» o «cuotas previstas: N/D» repetían el
 * total o no decían nada: se ocultan. Si falta algún tipo, se muestran.
 */
export function planHiddenKeys(plan: Record<string, unknown>): string[] {
    const base = typeof plan.base_currency === 'string' ? plan.base_currency.toUpperCase() : null;
    const planCurrency = typeof plan.monthly_contribution_currency === 'string' && plan.monthly_contribution_currency
        ? plan.monthly_contribution_currency.toUpperCase()
        : null;
    const empty = (value: unknown) => !Array.isArray(value) || value.length === 0;
    const noFx = (planCurrency === null || planCurrency === base)
        && plan.contributions_complete !== false
        && empty(plan.contributions_missing_fx)
        && empty(plan.expected_missing_fx)
        && empty(plan.expected_periods);
    // «Plan configurado: Sí» es tautológico dentro de la propia tarjeta del plan.
    return noFx ? [...BASE_HIDDEN_PLAN_KEYS, ...FX_DETAIL_KEYS] : BASE_HIDDEN_PLAN_KEYS;
}

/** Extrae tickers del drift (current_weights "ticker:XXX", deviations kind ticker) y del plan (targets kind ticker) */
function extractPlanTickers(drift: DataRecord | null, plan: DataRecord | null): string[] {
    const found = new Set<string>();

    const weights = drift?.current_weights;
    if (weights !== null && typeof weights === 'object' && !Array.isArray(weights)) {
        for (const key of Object.keys(weights)) {
            const match = /^ticker:(.+)$/i.exec(key);
            if (match) found.add(match[1].trim().toUpperCase());
        }
    }

    const collectTickerLabels = (items: unknown) => {
        if (!Array.isArray(items)) return;
        for (const item of items) {
            if (item === null || typeof item !== 'object' || Array.isArray(item)) continue;
            const record = item as DataRecord;
            if (record.kind === 'ticker' && typeof record.label === 'string' && record.label.trim()) {
                found.add(record.label.trim().toUpperCase());
            }
        }
    };
    collectTickerLabels(drift?.deviations);
    collectTickerLabels(drift?.suggestions);
    collectTickerLabels(plan?.target_allocations);

    return [...found].filter(Boolean).sort();
}

export default function PlanView({ initialPlan, initialContributions, initialDrift, initialSplit = null, currencyContractEnabled = false, staleAt = null, cacheUserId = null }: PlanViewProps) {
    const t = useT();
    const f = useFormat();
    const locale = useLocale();
    const readOnly = staleAt != null;
    // Último dato bueno: solo se guarda el plan FRESCO (props del servidor).
    // En modo guardado (staleAt) no se escribe: un fallo nunca pisa el
    // último dato bueno.
    const cache = usePrivateViewCache();
    useEffect(() => {
        if (cacheUserId && !staleAt) {
            writeCachedPlan(cache, cacheUserId, {
                plan: initialPlan,
                contributions: initialContributions,
                drift: initialDrift,
                split: initialSplit ?? null,
                currencyContractEnabled: currencyContractEnabled ?? false,
                fetchedAt: new Date().toISOString(),
            });
        }
    }, [cache, cacheUserId, staleAt, initialPlan, initialContributions, initialDrift, initialSplit, currencyContractEnabled]);
    const staleBanner = staleAt ? (
        <StaleDataBanner
            cachedAtText={t('ui.system.staleData', { time: f.formatUserDateTime(staleAt) })}
            retryLabel={t('common.actions.retry')}
        />
    ) : null;
    // Los sectores llegan en inglés del backend: en es-ES se traducen con
    // etiquetaSector; en en-US se muestran tal cual (ya llegan en inglés).
    const sector = (name: string): string => (locale === 'en' ? name : etiquetaSector(name));
    const cashLabel = t('plan.kind.cash');
    const tickerPrefix = `${t('plan.kind.ticker')}: `;
    const assetClassPrefix = `${t('plan.kind.assetClass')}: `;
    const cashKey = `${assetClassPrefix}${cashLabel}`;

    /** Etiquetas de las claves que devuelve GET /api/plan
     *  (investment_plan_service.plan_metrics). Sin ellas la tarjeta pintaba la
     *  clave cruda en mayúsculas: «PLAN_EXISTS», «MONTHLY_CONTRIBUTION»... */
    const PLAN_LABELS: Record<string, string> = {
        plan_exists: t('plan.planKeys.plan_exists'),
        id: t('plan.planKeys.id'),
        base_currency: t('plan.planKeys.base_currency'),
        monthly_contribution: t('plan.planKeys.monthly_contribution'),
        start_date: t('plan.planKeys.start_date'),
        horizon_years: t('plan.planKeys.horizon_years'),
        months_elapsed: t('plan.planKeys.months_elapsed'),
        expected_contributions_base: t('plan.planKeys.expected_contributions_base'),
        actual_contributions_base: t('plan.planKeys.actual_contributions_base'),
        actual_contributions_converted_base: t('plan.planKeys.actual_contributions_converted_base'),
        contributions_complete: t('plan.planKeys.contributions_complete'),
        contributions_missing_fx: t('plan.planKeys.contributions_missing_fx'),
        gap_base: t('plan.planKeys.gap_base'),
        on_track: t('plan.planKeys.on_track'),
        target_allocations: t('plan.planKeys.target_allocations'),
        monthly_contribution_currency: t('plan.planKeys.monthly_contribution_currency'),
        monthly_currency_recorded: t('plan.planKeys.monthly_currency_recorded'),
        currency_contract_enabled: t('plan.planKeys.currency_contract_enabled'),
        expected_basis: t('plan.planKeys.expected_basis'),
        expected_periods: t('plan.planKeys.expected_periods'),
        expected_contributions_converted_base: t('plan.planKeys.expected_contributions_converted_base'),
        expected_missing_fx: t('plan.planKeys.expected_missing_fx'),
        expected_conversion_complete: t('plan.planKeys.expected_conversion_complete'),
    };

    /** Claves de GET /api/plan/drift (investment_plan_service.drift_analysis). */
    const DRIFT_LABELS: Record<string, string> = {
        plan_exists: t('plan.driftKeys.plan_exists'),
        status: t('common.labels.status'),
        portfolio_value_base: t('plan.driftKeys.portfolio_value_base'),
        cash_base: t('plan.driftKeys.cash_base'),
        missing_fx: t('plan.driftKeys.missing_fx'),
        suggestions_blocked: t('plan.driftKeys.suggestions_blocked'),
        current_weights: t('plan.driftKeys.current_weights'),
        weights_basis: t('plan.driftKeys.weights_basis'),
        current_weights_gross: t('plan.driftKeys.current_weights_gross'),
        gross_weights_basis: t('plan.driftKeys.gross_weights_basis'),
        gross_exposure_base: t('plan.driftKeys.gross_exposure_base'),
        deviations: t('plan.driftKeys.deviations'),
        suggestions: t('plan.driftKeys.suggestions'),
        next_contribution: t('plan.driftKeys.next_contribution'),
        next_contribution_currency: t('plan.driftKeys.next_contribution_currency'),
        next_contribution_basis: t('plan.driftKeys.next_contribution_basis'),
        underweight_gaps: t('plan.driftKeys.underweight_gaps'),
        contribution_rebalance: t('plan.driftKeys.contribution_rebalance'),
    };

    /** Etiquetas de GET /api/plan/contributions. `external_id` no se declara en la
     *  respuesta (plan.list_contributions), así que salía siempre a «—». */
    const CONTRIBUTION_LABELS: Record<string, string> = {
        id: t('plan.contributionKeys.id'),
        date: t('common.labels.date'),
        kind: t('plan.contributionKeys.kind'),
        source: t('plan.contributionKeys.source'),
        amount: t('plan.contributionKeys.amount'),
        currency: t('plan.contributionKeys.currency'),
        note: t('plan.contributionKeys.note'),
    };

    const PLAN_KIND: Record<string, string> = { ticker: t('plan.kind.ticker'), sector: t('plan.kind.sector'), asset_class: t('plan.kind.assetClass') };
    /** Valores de `kind` que manda el drift en missing_fx (cash/position): no son
     *  tipos de objetivo (PLAN_KIND) y salían en inglés en la tarjeta de desviación. */
    const DRIFT_KIND: Record<string, string> = { cash: t('plan.kind.cash'), position: t('plan.kind.position') };
    const FIELD_LABELS: Record<string, string> = {
        kind: t('plan.fieldKeys.kind'), label: t('plan.fieldKeys.label'), target_pct: t('plan.fieldKeys.target_pct'), band_pct: t('plan.fieldKeys.band_pct'),
        direction: t('plan.fieldKeys.direction'), detail: t('plan.fieldKeys.detail'), within_band: t('plan.fieldKeys.within_band'), current_pct: t('plan.fieldKeys.current_pct'), deviation_pct: t('plan.fieldKeys.deviation_pct'), action: t('plan.fieldKeys.action'), amount_base: t('plan.fieldKeys.amount_base'),
        // Claves de missing_fx (drift y contributions_missing_fx): antes caían al
        // fallback y el usuario leía «quote currency», «as of» y «position» en crudo.
        quote_currency: t('plan.fieldKeys.quote_currency'), base_currency: t('plan.fieldKeys.base_currency'), as_of: t('plan.fieldKeys.as_of'), ticker: t('plan.fieldKeys.ticker'),
        fiscal_fifo: t('plan.fieldKeys.fiscal_fifo'),
    };

    /** Coste fiscal FIFO de una venta de rebalanceo (drift.suggestions[].fiscal_fifo):
     *  resumen legible, nunca el objeto crudo con lotes y claves en inglés. */
    function planFiscal(value: unknown): string {
        if (!value || typeof value !== 'object' || Array.isArray(value)) return t('common.na');
        const record = value as DataRecord;
        const money = (item: unknown) => typeof item === 'number' ? f.formatMoney(item, 'EUR') : t('common.na');
        if (record.status === 'ok' && typeof record.gain_eur === 'number') {
            const band = record.tax_band_eur && typeof record.tax_band_eur === 'object' && !Array.isArray(record.tax_band_eur)
                ? record.tax_band_eur as DataRecord : {};
            const base = record.gain_eur >= 0
                ? t('plan.values.fiscalGain', { gain: money(record.gain_eur), cost: money(record.cost_eur), min: money(band.min_eur), max: money(band.max_eur) })
                : t('plan.values.fiscalLoss', { loss: money(-record.gain_eur), cost: money(record.cost_eur) })
                    + (typeof record.repurchase_deadline === 'string'
                        ? t('plan.values.fiscalRepurchaseThrough', { deadline: f.formatMarketDate(record.repurchase_deadline) })
                        : t('plan.values.fiscalRepurchaseBySecurity'));
            return typeof record.blocked_loss_eur === 'number' && record.blocked_loss_eur > 0
                ? base + t('plan.values.fiscalBlocked', { blocked: money(record.blocked_loss_eur) })
                : base;
        }
        // El motivo llega del backend en castellano: en inglés, texto genérico.
        if (locale === 'en') return t('plan.values.fiscalUnavailable');
        return typeof record.reason === 'string' && record.reason
            ? t('plan.values.fiscalSinDatos', { reason: record.reason })
            : t('plan.values.fiscalUnavailable');
    }

    function planValue(value: unknown, currency?: string, weights = false): string {
        if (value == null) return t('common.na');
        if (Array.isArray(value)) return value.length ? value.map(item => planValue(item, currency, weights)).join('\n\n') : t('common.na');
        if (typeof value === 'object') {
            const record = value as DataRecord;
            // asset_class:Cash llega en inglés del contrato; en la cabecera se veía
            // «Clase de activo: Cash» (las claves ticker:/asset_class: ya traducen Caja).
            const heading = typeof record.kind === 'string' && typeof record.label === 'string'
                ? `${PLAN_KIND[record.kind] ?? record.kind}: ${record.label === 'Cash' ? cashLabel : sector(record.label)}` : null;
            const lines = Object.entries(value).filter(([key]) => !heading || (key !== 'kind' && key !== 'label')).map(([key, item]) => {
            // El detalle llega del backend con la etiqueta cruda («Technology está…»):
            // se sustituye por la misma etiqueta traducida que la cabecera.
            if (key === 'detail' && heading && typeof item === 'string' && typeof record.label === 'string' && item.startsWith(record.label)) {
                item = (record.label === 'Cash' ? cashLabel : sector(record.label)) + item.slice(record.label.length);
            }
            const text = key === 'fiscal_fifo' ? planFiscal(item)
                : (weights || key.endsWith('_pct') || key.startsWith('ticker:') || key.startsWith('asset_class:')) ? f.formatPercent(item as number, { fromRatio: false, digits: 2 })
                : key === 'amount_base' ? (currency ? f.formatMoney(item as number, currency) : t('common.na'))
                : key === 'kind' ? PLAN_KIND[String(item)] ?? DRIFT_KIND[String(item)] ?? String(item)
                : key === 'as_of' ? f.formatDate(item as string | null) : planValue(item, currency);
            return `${FIELD_LABELS[key] ?? sector(key.replace(/^ticker:/, tickerPrefix).replace(/^asset_class:Cash$/, cashKey).replace(/^asset_class:/, assetClassPrefix).replaceAll('_', ' '))}: ${text}`;
        });
            return [heading, ...lines].filter(Boolean).join('\n');
        }
        if (typeof value === 'number') return f.formatNumber(value);
        if (typeof value === 'boolean') return value ? t('plan.values.yes') : t('plan.values.no');
        const text = String(value);
        const cleanText = text.replace(/\besta\b/g, 'está').replace(/([+-]?\d+\.\d+) puntos/g, (_all, number) => `${number.startsWith('+') ? '+' : ''}${f.formatNumber(Number(number), {maximumFractionDigits: 2})} puntos`);
        const statusLabels: Record<string, string> = {
            ok: t('plan.values.statusOk'),
            incomplete_fx: t('plan.values.statusIncompleteFx'),
            empty_portfolio: t('plan.values.statusEmptyPortfolio'),
            nonpositive_equity: t('plan.values.statusNonpositiveEquity'),
            buy: t('plan.values.buy'),
            sell: t('plan.values.sell'),
            net_portfolio_value: t('plan.values.netBasis'),
            gross_positions_excluding_cash: t('plan.values.grossBasis'),
        };
        // Detalle de la sugerencia (investment_plan_service): el backend lo manda en castellano.
        const drift = locale === 'en' ? /^([\s\S]+) está (\S+) puntos por (debajo|encima) del objetivo$/.exec(cleanText) : null;
        if (drift) return t(drift[3] === 'debajo' ? 'plan.values.belowTarget' : 'plan.values.aboveTarget', { label: drift[1], points: drift[2] });
        return statusLabels[text] ?? sector(cleanText.replace(/^ticker:/, tickerPrefix).replace(/^asset_class:Cash$/, cashKey).replace(/^asset_class:/, assetClassPrefix));
    }
    const planMoney = (value: unknown, record: DataRecord) =>
        typeof record.base_currency === 'string' ? f.formatMoney(value as number | string | null, record.base_currency) : t('common.na');
    /** monthly_contribution es INPUT crudo del usuario (el diálogo lo captura en €,
     *  PlanSetupDialog), no un importe convertido a divisa base: sin cartera no hay
     *  base_currency y planMoney lo pintaba N/D escondiendo el dato. Sin cartera se
     *  muestra en EUR, la divisa en la que el usuario lo introdujo; con cartera se
     *  mantiene la divisa base como antes. Los campos *_base sí necesitan FX y su
     *  N/D sin cartera es honesto. */
    const planMonthly = (value: unknown, record: DataRecord) => {
        // Divisa registrada con el plan: es la verdad del importe, con o sin cartera.
        const recorded = typeof record.monthly_contribution_currency === 'string' && record.monthly_contribution_currency
            ? record.monthly_contribution_currency
            : null;
        if (recorded) return f.formatMoney(value as number | string | null, recorded);
        // Plan legacy sin divisa (contrato activo, o el backend marca monthly_currency_recorded=false):
        // importe crudo, sin simbolo inventado. Coherente con «Próxima aportación», que lee el mismo campo.
        if (record.currency_contract_enabled === true || record.monthly_currency_recorded === false) {
            return typeof value === 'number' ? `${f.formatNumber(value)} ${t('plan.values.currencyNotRegistered')}` : t('common.na');
        }
        return typeof record.base_currency === 'string'
            ? f.formatMoney(value as number | string | null, record.base_currency)
            : f.formatMoney(value as number | string | null, 'EUR');
    };
    /** next_contribution es el importe del plan en SU divisa (next_contribution_currency),
     *  nunca en base. Null = bloqueado (capability off con divisa distinta de la base). */
    const planNext = (value: unknown, record: DataRecord) =>
        typeof record.next_contribution_currency === 'string' && record.next_contribution_currency
            ? f.formatMoney(value as number | string | null, record.next_contribution_currency)
            : typeof value === 'number' ? `${f.formatNumber(value)} ${t('plan.values.currencyNotRegistered')}` : t('common.na');
    /** Resumen de cuotas previstas: «pendiente de vencimiento» no es un error ni un FX faltante. */
    const planExpectedPeriods = (value: unknown, record: DataRecord) => {
        // Contrato activo y divisa sin registrar: las cuotas no se pueden calcular, no es «0 cuotas».
        if (record.currency_contract_enabled === true && record.monthly_currency_recorded !== true) {
            return t('plan.values.periodsNotCalculable');
        }
        // Plan legacy: el backend no desglosa cuotas (lista vacía); «0 convertidas,
        // 0 pendientes» contradecía las «Aportaciones previstas» de arriba.
        if (!Array.isArray(value) || value.length === 0) return t('common.na');
        const count = (status: string) => value.filter((p) => p && typeof p === 'object' && (p as Record<string, unknown>).status === status).length;
        const parts = [t('plan.values.periodsConverted', { n: count('converted') }), t('plan.values.periodsPending', { n: count('pending_due_date') })];
        const missing = count('missing_rate');
        if (missing > 0) parts.push(t('plan.values.periodsMissingFx', { n: missing }));
        return parts.join(', ');
    };
    /** Cuotas vencidas sin tipo de cambio en o antes de su fecha: resumen legible, no claves crudas. */
    const planExpectedMissingFx = (value: unknown) => {
        if (!Array.isArray(value) || value.length === 0) return '—';
        const rows = value.filter((r): r is Record<string, unknown> => !!r && typeof r === 'object');
        const first = rows[0] ?? {};
        const last = rows[rows.length - 1] ?? {};
        const pair = typeof first.quote_currency === 'string' && typeof first.base_currency === 'string' ? ` ${first.quote_currency}→${first.base_currency}` : '';
        const range = typeof first.due_date === 'string' && typeof last.due_date === 'string'
            ? ` ${t('plan.values.expectedMissingFxRange', { first: f.formatMarketDate(first.due_date), last: f.formatMarketDate(last.due_date) })}` : '';
        return t('plan.values.expectedMissingFx', {
            count: rows.length,
            unit: rows.length === 1 ? t('plan.values.expectedMissingFxUnit') : t('plan.values.expectedMissingFxUnitPlural'),
            pair,
            range,
        });
    };
    /** Aportaciones registradas que no se pueden convertir a la divisa base: resumen legible,
     *  no «contribution id: 4 · quote currency: USD · as of: …». */
    const planContributionsMissingFx = (value: unknown) => {
        if (!Array.isArray(value) || value.length === 0) return '—';
        const rows = value.filter((r): r is Record<string, unknown> => !!r && typeof r === 'object');
        const pairs = [...new Set(rows
            .filter((r) => typeof r.quote_currency === 'string' && typeof r.base_currency === 'string')
            .map((r) => `${String(r.quote_currency).toUpperCase()}→${String(r.base_currency).toUpperCase()}`))];
        const dates = rows.map((r) => (typeof r.as_of === 'string' ? f.formatMarketDate(r.as_of) : null)).filter(Boolean);
        const shown = dates.length > 3 ? [...dates.slice(0, 3), t('plan.values.andMore', { n: f.formatNumber(dates.length - 3) })] : dates;
        return t('plan.values.contributionsMissingFx', {
            count: rows.length,
            unit: rows.length === 1 ? t('plan.values.contributionsMissingFxUnit') : t('plan.values.contributionsMissingFxUnitPlural'),
            pairs: pairs.length ? ` ${pairs.join(', ')}` : '',
            dates: shown.length ? ` (${shown.join(', ')})` : '',
        });
    };
    const PLAN_FORMAT = {contributions_missing_fx: planContributionsMissingFx, start_date: (value: unknown) => f.formatMarketDate(value as string), monthly_contribution: planMonthly, next_contribution: planNext, expected_periods: planExpectedPeriods, expected_missing_fx: planExpectedMissingFx, ...Object.fromEntries(['expected_contributions_base', 'expected_contributions_converted_base', 'actual_contributions_base', 'actual_contributions_converted_base', 'gap_base', 'portfolio_value_base', 'cash_base', 'gross_exposure_base'].map(key => [key, planMoney]))};
    const DETAIL_FORMAT = Object.fromEntries(['target_allocations', 'current_weights', 'current_weights_gross', 'deviations', 'suggestions', 'missing_fx', 'status', 'weights_basis', 'gross_weights_basis'].map(key => [key, (value: unknown, record: DataRecord) => planValue(value, typeof record.base_currency === 'string' ? record.base_currency : undefined, key === 'current_weights' || key === 'current_weights_gross')]));

    const partialDrift = initialDrift?.status === 'incomplete_fx';
    const DRIFT_FORMAT = {
        ...PLAN_FORMAT,
        ...DETAIL_FORMAT,
        portfolio_value_base: (value: unknown, record: DataRecord) => record.status === 'incomplete_fx'
            ? t('plan.partialPortfolio', { value: planMoney(value, record) })
            : planMoney(value, record),
        ...Object.fromEntries(['current_weights', 'current_weights_gross', 'deviations'].map(key => [
            key, (value: unknown, record: DataRecord) => record.status === 'incomplete_fx'
                ? t('plan.partialWeights')
                : DETAIL_FORMAT[key](value, record),
        ])),
    };

    const tickers = extractPlanTickers(initialDrift, initialPlan);

    /** Enlace de navegación cruzada Plan → Cartera: la desviación y los pesos del
     *  plan se calculan SOBRE la cartera, así que cada estado (con datos o vacío)
     *  ofrece el salto a su fuente en vez de quedarse en texto muerto. */
    const linkCartera = (
        <Link
            href="/portfolio"
            className="inline-flex min-h-[44px] items-center rounded-lg border border-teal-700/60 px-3 text-sm font-medium text-teal-300 transition hover:border-teal-500 hover:text-teal-200"
        >
            {t('plan.viewPortfolio')}
        </Link>
    );

    // Sin plan la página es UNA guía de creación, no cuatro secciones que
    // repiten cada una su «sin datos» («No hay plan configurado», «sin
    // posiciones», «sin desviación», «sin aportaciones»): superficie a medias
    // medida en prod (auditoría 29-oct-2026) contra la regla «nada a medias».
    // Se guía la creación en vez de ocultar la pestaña porque escondiéndola
    // el alta quedaría indescubrible. `getPlan` normaliza {plan_exists:false}
    // a null y un backend caído sale antes por BackendOffline, así que
    // null aquí significa exactamente «todavía no tienes plan».
    if (initialPlan === null) {
        return (
            <div className="grid gap-6">
                {staleBanner}
                {initialDrift && typeof initialDrift.portfolio_value_base === 'number' && initialDrift.portfolio_value_base > 0 ? (
                    <p className="text-sm text-gray-300" data-testid="plan-empty-portfolio">
                        {t(partialDrift ? 'plan.partialPortfolio' : 'plan.emptyPortfolio', {
                            value: f.formatMoney(
                                initialDrift.portfolio_value_base,
                                typeof initialDrift.base_currency === 'string' ? initialDrift.base_currency : 'EUR',
                            ),
                        })}
                    </p>
                ) : null}
                {/* Vista previa con la cartera real (drift sin plan): pesos
                    de hoy etiquetados como tal, sin objetivo inventado.
                    Antes el drift sin plan no traía ni el valor total y la
                    página era solo texto de guía. */}
                {(() => {
                    if (partialDrift) return null;
                    const weights = initialDrift?.current_weights;
                    if (!weights || typeof weights !== 'object' || Array.isArray(weights)) return null;
                    // Base neta (posiciones + caja/deuda) y, para posiciones,
                    // tambien la bruta sin caja de Cartera: sin las dos bases
                    // rotuladas el mismo peso parecia contradecirse. Cortos y
                    // deuda se ensenan con signo, no se esconden.
                    const gross = initialDrift?.current_weights_gross;
                    const grossOf = (key: string): number | null => {
                        if (!gross || typeof gross !== 'object' || Array.isArray(gross)) return null;
                        const value = (gross as Record<string, unknown>)[key];
                        return typeof value === 'number' && Number.isFinite(value) ? value : null;
                    };
                    const rows = Object.entries(weights as Record<string, unknown>)
                        .filter(([key, value]) => (key.startsWith('ticker:') || key === 'asset_class:Cash')
                            && typeof value === 'number' && Number.isFinite(value) && value !== 0)
                        .map(([key, value]) => ({
                            label: key === 'asset_class:Cash' ? t('plan.kind.cash') : key.slice('ticker:'.length),
                            pct: value as number,
                            grossPct: key === 'asset_class:Cash' ? null : grossOf(key),
                        }))
                        .sort((a, b) => Math.abs(b.pct) - Math.abs(a.pct))
                        .slice(0, 8);
                    if (rows.length === 0) return null;
                    return (
                        <section className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="plan-preview">
                            <h2 className="text-base font-semibold text-gray-100">{t('plan.previewTitle')}</h2>
                            <p className="mt-1 text-sm leading-6 text-gray-400">{t('plan.previewHint')}</p>
                            <ul className="mt-3 grid gap-2 text-sm text-gray-200 sm:grid-cols-2">
                                {rows.map((row) => (
                                    <li key={row.label} className="flex min-h-11 items-center rounded-lg border border-gray-800 px-3 py-2">
                                        {row.grossPct !== null
                                            ? t('plan.previewWeightGross', { label: row.label, pct: f.formatPercent(row.pct / 100), gross: f.formatPercent(row.grossPct / 100) })
                                            : t('plan.previewWeight', { label: row.label, pct: f.formatPercent(row.pct / 100) })}
                                    </li>
                                ))}
                            </ul>
                        </section>
                    );
                })()}
                <EmptyState
                    icon={Target}
                    title={t('plan.empty')}
                    description={t('plan.emptyGuide')}
                    action={readOnly ? undefined : <PlanSetupButton initial={{ plan_exists: false, currency_contract_enabled: currencyContractEnabled, monthly_contribution_currency: typeof initialDrift?.base_currency === 'string' ? initialDrift.base_currency : undefined }} />}
                />
                {/* Guia en tres pasos: que se decide al crear el plan y que
                    se vera despues, antes de abrir el formulario. */}
                <ol className="grid gap-2 text-sm text-gray-300 sm:grid-cols-3" data-testid="plan-empty-steps">
                    {[t('plan.emptyStep1'), t('plan.emptyStep2'), t('plan.emptyStep3')].map((step, i) => (
                        <li key={step} className="flex gap-2 rounded-lg border border-gray-800 bg-surface-1 px-3 py-2">
                            <span aria-hidden="true" className="font-semibold text-teal-300">{i + 1}.</span>
                            <span>{step}</span>
                        </li>
                    ))}
                </ol>
                {/* Sin plan la página no queda en un vacío con un botón:
                    salidas reales que no necesitan plan creado. */}
                <nav aria-label={t('plan.emptyNext')} className="flex flex-wrap items-center gap-3 text-sm">
                    <span className="text-gray-500">{t('plan.emptyNext')}:</span>
                    <Link className="inline-flex min-h-11 items-center font-medium text-teal-300 hover:text-teal-200" href="/dca">
                        {t('nav.items.oportunidadesDca')}
                    </Link>
                    <Link className="inline-flex min-h-11 items-center font-medium text-teal-300 hover:text-teal-200" href="/portfolio?tab=prevision">
                        {t('plan.emptyForecast')}
                    </Link>
                    <Link className="inline-flex min-h-11 items-center font-medium text-teal-300 hover:text-teal-200" href="/watchlist">
                        {t('nav.items.watchlist')}
                    </Link>
                    <Link className="inline-flex min-h-11 items-center font-medium text-teal-300 hover:text-teal-200" href="/discover">
                        {t('nav.items.discover')}
                    </Link>
                </nav>
            </div>
        );
    }

    // Divisa por defecto de una aportación: la registrada en el plan; si no, la base.
    const planCurrency = typeof initialPlan.monthly_contribution_currency === 'string' && initialPlan.monthly_contribution_currency
        ? initialPlan.monthly_contribution_currency
        : typeof initialPlan.base_currency === 'string' ? initialPlan.base_currency : 'EUR';
    const contributionDialog = (
        <PlanContributionButton
            defaultAmount={typeof initialPlan.monthly_contribution === 'number' ? initialPlan.monthly_contribution : null}
            defaultCurrency={planCurrency}
        />
    );

    return (
        <div className="grid gap-6">
            {staleBanner}
            <RecordDetail
                title={t('plan.sections.goalTitle')}
                titleAs="h2"
                description={t('plan.sections.goalDescription')}
                icon={<Target className="h-5 w-5 text-teal-400" />}
                record={initialPlan}
                fetchRecord={readOnly ? undefined : getPlan}
                columnLabels={PLAN_LABELS}
                hiddenKeys={planHiddenKeys(initialPlan)}
                formatColumns={{...PLAN_FORMAT, ...DETAIL_FORMAT}}
                maxKeys={20}
                emptyMessage={t('plan.empty')}
                emptyAction={readOnly ? undefined : <PlanSetupButton />}
                actions={!readOnly && initialPlan?.plan_exists === true ? <PlanSetupButton triggerLabel={t('plan.setup.edit')} initial={initialPlan} /> : undefined}
            />

            {initialPlan?.plan_exists === true ? <ContributionSplitCard split={initialSplit} /> : null}

            <Card>
                <CardHeader className="border-b border-gray-700/50 pb-4">
                    <div className="flex items-center gap-3">
                        <Crosshair className="h-5 w-5 text-teal-400" />
                        <div>
                            <CardTitle as="h2" className="text-lg font-semibold text-gray-100">
                                {t('plan.sections.positionsTitle')}{tickers.length > 0 ? ` (${f.formatNumber(tickers.length)})` : ''}
                            </CardTitle>
                            <CardDescription className="mt-0.5 text-sm text-gray-500">
                                {t('plan.sections.positionsDescription')}
                            </CardDescription>
                        </div>
                    </div>
                </CardHeader>
                <CardContent className="pt-4">
                    {tickers.length === 0 ? (
                        <div className="flex flex-col items-center gap-3 py-6">
                            <p className="text-center text-sm text-gray-500">
                                {t('plan.sections.positionsEmpty')}
                            </p>
                            {linkCartera}
                        </div>
                    ) : (
                        <div className="flex flex-wrap gap-2">
                            {tickers.map((ticker) => (
                                <Link
                                    key={ticker}
                                    href={`/research/${encodeURIComponent(ticker)}`}
                                    // Medido a 375 px (29-nov-2026): 34-36 px de alto y
                                    // 34 px de ancho en tickers cortos («V»). En móvil el
                                    // chip pasa a 44x44 con el texto centrado.
                                    className="inline-flex items-center rounded-lg border border-gray-700 px-3 py-1.5 font-mono text-sm font-semibold text-teal-300 transition hover:border-teal-700 hover:text-teal-200 max-sm:min-h-11 max-sm:min-w-11 max-sm:justify-center"
                                >
                                    {ticker}
                                </Link>
                            ))}
                        </div>
                    )}
                </CardContent>
            </Card>

            {(() => {
                // Reconciliación visible de Desviaciones: los pesos por
                // ticker (netos) más caja/deuda suman el 100 % del
                // patrimonio neto. Sin la suma, «Peso actual (neto)» no
                // cuadraba a ojo con Cartera (base bruta sin caja) y la
                // caja/deuda quedaba escondida en el detalle genérico.
                // Con FX pendiente esos pesos se normalizan sobre el subconjunto valorado.
                if (initialDrift?.status !== 'ok') return null;
                const weights = initialDrift?.current_weights;
                if (!weights || typeof weights !== 'object' || Array.isArray(weights)) return null;
                const entries = Object.entries(weights as Record<string, unknown>)
                    .filter(([key, value]) => (key.startsWith('ticker:') || key === 'asset_class:Cash')
                        && typeof value === 'number' && Number.isFinite(value));
                if (entries.length === 0) return null;
                const sum = entries.reduce((total, [, value]) => total + (value as number), 0);
                return (
                    <p className="text-sm tabular-nums text-gray-300" data-testid="plan-weights-sum">
                        {t('plan.weightsSum', { sum: f.formatPercent(sum / 100) })}
                    </p>
                );
            })()}
            <RecordDetail
                title={t('plan.sections.driftTitle')}
                titleAs="h2"
                description={t('plan.sections.driftDescription')}
                icon={<PiggyBank className="h-5 w-5 text-teal-400" />}
                record={initialDrift}
                fetchRecord={readOnly ? undefined : getPlanDrift}
                columnLabels={DRIFT_LABELS}
                hiddenKeys={['base_currency', 'next_contribution_currency', 'next_contribution_basis', 'underweight_gaps']}
                formatColumns={DRIFT_FORMAT}
                maxKeys={24}
                emptyMessage={t('plan.sections.driftEmpty')}
                emptyAction={linkCartera}
                actions={linkCartera}
            />

            <RecordList
                // RecordList guarda sus filas en estado local: al alta/baja,
                // router.refresh() trae props nuevas y la clave fuerza a pintarlas.
                key={`${staleAt ?? 'fresh'}:${initialContributions.map((row) => `${String(row.source ?? 'plan')}-${String(row.id ?? '')}`).join(',')}`}
                title={`${t('plan.sections.contributionsTitle')}${initialContributions.length > 0 ? ` (${f.formatNumber(initialContributions.length)})` : ''}`}
                titleAs="h2"
                description={t('plan.sections.contributionsDescription')}
                icon={<Landmark className="h-5 w-5 text-teal-400" />}
                records={initialContributions}
                fetchRecords={readOnly ? undefined : getPlanContributions}
                columns={['date', 'kind', 'source', 'amount', 'currency', 'note']}
                columnLabels={CONTRIBUTION_LABELS}
                formatColumns={{
                    date: (value) => f.formatMarketDate(value as string),
                    currency: (value) => (typeof value === 'string' && value ? value.toUpperCase() : t('common.na')),
                    kind: (value) => t(value === 'withdrawal'
                        ? 'plan.contributionKeys.kindWithdrawal'
                        : 'plan.contributionKeys.kindContribution'),
                    source: (value) => t(value === 'broker'
                        ? 'plan.contributionKeys.sourceBroker'
                        : 'plan.contributionKeys.sourcePlan'),
                    // Una retirada resta: sin signo se leía como aportación
                    // positiva mientras los totales la restaban.
                    amount: (value, record) => {
                        const amount = typeof value === 'number' ? value : Number(value);
                        const signed = record.kind === 'withdrawal' && Number.isFinite(amount)
                            ? -Math.abs(amount)
                            : value;
                        return f.formatMoney(signed as number | string | null, typeof record.currency === 'string' ? record.currency : 'EUR');
                    },
                }}
                emptyMessage={t('plan.sections.contributionsEmpty')}
                emptyAction={readOnly ? undefined : contributionDialog}
                footer={!readOnly && initialContributions.length > 0 ? <div className="flex justify-end">{contributionDialog}</div> : undefined}
                rowActions={readOnly ? undefined : (record) => typeof record.id === 'number' && record.source !== 'broker' ? (
                    <DeleteContributionButton
                        contributionId={record.id}
                        label={`${f.formatMarketDate(String(record.date ?? ''))} · ${f.formatMoney(record.amount as number | string | null, typeof record.currency === 'string' && record.currency ? record.currency.toUpperCase() : 'EUR')}`}
                    />
                ) : null}
            />
        </div>
    );
}
