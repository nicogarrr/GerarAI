'use client';

import Link from 'next/link';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Briefcase, Gauge } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { RecordDetail, formatRecordValue, type DataRecord } from '@/components/data/RecordViews';
import type { Locale } from '@/lib/i18n/locale';
import { etiquetaFactor, etiquetaSector, etiquetaSeveridad } from '@/lib/labels';
import { useT, useFormat } from '@/lib/i18n/client';
import { formatWipeoutShock } from '@/lib/portfolio/wipeout-display';
import { valuationHoldReason } from '@/lib/portfolio/forecast-excluded-reason';
import { isMarginDebtAlert, riskAlertText } from '@/lib/risk/alert-text';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import { isValidCurrencyCode, type Formatters, type NumericInput } from '@/lib/format';
import { getRiskDashboard } from '@/lib/actions/risk.actions';
import { portfolioScopeLabel, type PortfolioScopeDeclaration } from '@/lib/portfolio-scope';

interface RiskDashboardViewProps {
    initialDashboard: DataRecord | null;
    /** Auto-refresco según horizonte (minutos); null = solo manual. */
    autoRefreshMinutes?: number | null;
}

function extractPositions(dashboard: DataRecord | null): DataRecord[] {
    if (!dashboard) return [];
    const raw = dashboard.positions;
    if (!Array.isArray(raw)) return [];
    return raw.filter(
        (item): item is DataRecord =>
            item !== null && typeof item === 'object' && !Array.isArray(item),
    );
}

function extractAlerts(dashboard: DataRecord | null): DataRecord[] {
    if (!dashboard) return [];
    const raw = dashboard.alerts;
    if (!Array.isArray(raw)) return [];
    return raw.filter(
        (item): item is DataRecord =>
            item !== null && typeof item === 'object' && !Array.isArray(item),
    );
}

/**
 * Explicación didáctica del umbral que dispara cada alerta. El motor solo
 * aplica reglas de concentración y liquidez (portfolio_risk.py): sin VaR ni
 * drawdown, y aquí se dice junto a cada alerta.
 */
function thresholdExplanation(t: TFunction, alert: DataRecord): string {
    const threshold = alert.threshold;
    if (threshold === 0.2) {
        return t('risk.thresholds.t20');
    }
    if (threshold === 0.1) {
        return t('risk.thresholds.t10');
    }
    if (threshold === 0) {
        return t(isMarginDebtAlert(alert.message) ? 'risk.thresholds.marginDebt' : 'risk.thresholds.t0');
    }
    return t('risk.thresholds.generic');
}

/** Resumen sin arrays anidados (positions/alerts se muestran en su propia tabla) */
function headlineRecord(dashboard: DataRecord | null): DataRecord | null {
    if (!dashboard) return null;
    const { positions: _positions, alerts: _alerts, ...rest } = dashboard;
    void _positions;
    void _alerts;
    return rest;
}

const RISK_LABEL_KEYS: Record<string, string> = {
    total_value: 'risk.labels.totalValue',
    equity_value: 'risk.labels.equityValue',
    cash: 'risk.labels.cash',
    top_1_weight: 'risk.labels.top1Weight',
    top_5_weight: 'risk.labels.top5Weight',
    weight_basis: 'risk.labels.weightBasis',
    cash_assets_base: 'risk.labels.cashAssetsBase',
    margin_debt_base: 'risk.labels.marginDebtBase',
    sector_exposure: 'risk.labels.sectorExposure',
    gross_exposure_pct_net: 'risk.labels.grossExposureNet',
    debt_pct_net: 'risk.labels.debtPctNet',
    top_1_weight_net: 'risk.labels.top1WeightNet',
    top_5_weight_net: 'risk.labels.top5WeightNet',
    sector_exposure_net: 'risk.labels.sectorExposureNet',
    wipeout_shock_pct: 'risk.labels.wipeoutShock',
    factor_exposure: 'risk.labels.factorExposure',
    status: 'risk.labels.status',
    base_currency: 'risk.labels.baseCurrency',
    cash_native: 'risk.labels.cashNative',
    missing_fx: 'risk.labels.missingFx',
    data_as_of: 'risk.labels.dataAsOf',
    cash_as_of: 'risk.labels.cashAsOf',
    fx_rates: 'risk.labels.fxRates',
    valuation_dates_differ: 'risk.labels.valuationDatesDiffer',
    valuation_hold: 'risk.labels.valuationHold',
    portfolio_scope: 'risk.labels.portfolioScope',
};

function riskStatusLabels(t: TFunction): Record<string, string> {
    return {
        ok: t('risk.status.ok'),
        incomplete_fx: t('risk.status.incompleteFx'),
        insufficient_data: t('risk.status.insufficientData'),
        incomplete_valuation: t('risk.status.incompleteValuation'),
    };
}

function humanizeRiskKey(t: TFunction, key: string): string {
    const known = RISK_LABEL_KEYS[key];
    if (known) return t(known as Parameters<TFunction>[0]);
    const words = key.replaceAll('_', ' ').trim();
    return words.charAt(0).toUpperCase() + words.slice(1);
}

function isRecord(value: unknown): value is DataRecord {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function riskBaseCurrency(dashboard: DataRecord | null): string | undefined {
    const declared = dashboard?.base_currency;
    return typeof declared === 'string' && isValidCurrencyCode(declared) ? declared : undefined;
}

function riskMoney(t: TFunction, f: Formatters, value: NumericInput, currency?: string): string {
    return isValidCurrencyCode(currency) ? f.formatMoney(value, currency) : t('common.na');
}

/** Mapa divisa -> importe ("EUR: 0") como texto "0 € · 12,50 US$". */
function currencyRecord(t: TFunction, f: Formatters, value: unknown): string {
    if (!isRecord(value)) return t('common.na');
    const entries = Object.entries(value);
    if (!entries.length) return t('risk.values.noBalances');
    return entries
        .map(([currency, amount]) => riskMoney(t, f, amount as number | string, currency))
        .join(' · ');
}

/** Mapa etiqueta -> peso (ratio) como "Tecnología 45,0 % · Salud 20,0 %". */
function exposureRecord(t: TFunction, f: Formatters, value: unknown, labelName: (name: string) => string = (name) => name): string {
    if (!isRecord(value)) return t('common.na');
    const entries = Object.entries(value);
    if (!entries.length) return t('risk.values.noData');
    return entries
        .map(([name, weight]) =>
            `${labelName(name)} ${typeof weight === 'number' ? f.formatPercent(weight, { fromRatio: true, digits: 1 }) : t('common.na')}`,
        )
        .join(' · ');
}

/** F41: el resumen llega con claves internas y JSON crudo; se presenta con
 *  etiquetas en español y valores formateados. Nunca se inventa: null -> NA,
 *  vacios -> estado honesto, claves desconocidas -> humanizadas tal cual. */
function humanizeRiskDashboard(t: TFunction, f: Formatters, dashboard: DataRecord | null): DataRecord | null {
    if (!dashboard) return null;
    const baseCurrency = riskBaseCurrency(dashboard);
    const display: DataRecord = {};
    for (const [key, value] of Object.entries(dashboard)) {
        // La procedencia sigue en la API; no se pinta como etiqueta de
        // fuente (decisión de producto 2026-10-31: sin etiquetas de fuente).
        if (key === 'provenance') continue;
        // Escenarios y bloque de margen van en su tarjeta (abajo), no
        // como JSON crudo en el resumen; el valor bruto de exposición
        // ya va como equity_value.
        if (key === 'scenarios' || key === 'margin' || key === 'gross_exposure_value') continue;
        // Instante técnico del cálculo: la fecha visible ya va en
        // data_as_of; sin etiqueta propia salía «COMPUTED AT» en crudo.
        if (key === 'computed_at') continue;
        // Ámbito declarado del total: enum del backend (all_tenant,
        // account_included…) que caía al else y se pintaba en crudo como
        // objeto. Se humaniza entero; sin valor conocido no se pinta.
        if (key === 'portfolio_scope') {
            const scopeText = portfolioScopeLabel(value as PortfolioScopeDeclaration, f.locale);
            if (scopeText) display[humanizeRiskKey(t, key)] = scopeText;
            continue;
        }
        const label = humanizeRiskKey(t, key);
        if (key === 'base_currency') {
            display[label] = baseCurrency ?? t('common.na');
        } else if (key === 'total_value' || key === 'equity_value') {
            display[label] = value === null || value === undefined
                ? `${t('common.na')} ${t('risk.values.missingFxNote')}`
                : riskMoney(t, f, value as number | string, baseCurrency);
        } else if (key === 'top_1_weight' || key === 'top_5_weight'
            || key === 'gross_exposure_pct_net' || key === 'debt_pct_net'
            || key === 'top_1_weight_net' || key === 'top_5_weight_net') {
            display[label] = typeof value === 'number' ? f.formatPercent(value, { fromRatio: true, digits: 1 }) : t('common.na');
        } else if (key === 'wipeout_shock_pct') {
            const shock = typeof value === 'number' ? formatWipeoutShock(f, value, 1) : null;
            display[label] = shock?.kind === 'interval'
                ? t('risk.netRisk.wipeoutInterval', { lower: shock.lower, upper: shock.upper })
                : shock?.value ?? t('common.na');
        } else if (key === 'weight_basis') {
            display[label] = value === 'gross_equity'
                ? t('risk.values.weightBasisGross')
                : t('risk.values.weightBasisTotal');
        } else if (key === 'cash_assets_base' || key === 'margin_debt_base') {
            display[label] = typeof value === 'number' ? riskMoney(t, f, value, baseCurrency) : t('common.na');
        } else if (key === 'cash' || key === 'cash_native') {
            display[label] = currencyRecord(t, f, value);
        } else if (key === 'sector_exposure' || key === 'sector_exposure_net') {
            if (value === null || value === undefined) {
                display[label] = t('common.na');
                continue;
            }
            // F208: las claves de sector llegan en inglés del backend y la
            // cabecera las pintaba tal cual; las posiciones ya usan etiquetaSector.
            display[label] = exposureRecord(t, f, value, (name) => etiquetaSector(name, f.locale));
        } else if (key === 'factor_exposure') {
            display[label] = exposureRecord(t, f, value, (name) => etiquetaFactor(name, f.locale));
        } else if (key === 'status') {
            display[label] = riskStatusLabels(t)[String(value)] ?? String(value);
        } else if (key === 'missing_fx') {
            // Sin faltas no se pinta la fila: "Sin tipo de cambio para: Ninguno" confundia.
            if (!Array.isArray(value) || value.length === 0) continue;
            display[label] = value
                .map((item) => (isRecord(item) ? String(item.ticker ?? item.quote_currency ?? item.currency ?? '?') : String(item)))
                .join(', ');
        } else if (key === 'valuation_hold') {
            // Como missing_fx: sin posiciones en suspenso no se pinta la fila.
            // Cada entrada declara ticker, motivo y fecha efectiva (risk_service).
            if (!Array.isArray(value) || value.length === 0) continue;
            display[label] = value
                .map((item) => {
                    if (!isRecord(item)) return String(item);
                    const reason = typeof item.reason === 'string' && item.reason ? `: ${valuationHoldReason(item.reason, f.locale)}` : '';
                    const since = typeof item.effective_date === 'string' && item.effective_date ? ` · ${f.formatDate(item.effective_date)}` : '';
                    return `${String(item.ticker ?? '?')}${reason}${since}`;
                })
                .join(' · ');
        } else if (key === 'cash_as_of') {
            display[label] = typeof value === 'string' && value ? f.formatDate(value) : t('common.na');
        } else if (key === 'fx_rates') {
            if (!Array.isArray(value) || value.length === 0) continue;
            display[label] = value
                .map((item) => {
                    if (!baseCurrency || !isRecord(item) || typeof item.rate !== 'number') return t('common.na');
                    const scope = item.scope === 'cash' ? t('risk.values.fxScopeCash') : t('risk.values.fxScopePositions');
                    return t('risk.values.fxRateLine', {
                        scope,
                        currency: String(item.currency),
                        rate: f.formatNumber(item.rate, { minimumFractionDigits: 4, maximumFractionDigits: 4 }),
                        base: baseCurrency,
                        date: typeof item.as_of === 'string' ? f.formatDate(item.as_of) : t('common.na'),
                    });
                })
                .join(' · ');
        } else if (key === 'valuation_dates_differ') {
            if (value !== true) continue;
            display[label] = t('risk.values.valuationDatesDiffer');
        } else if (key === 'data_as_of') {
            display[label] = typeof value === 'string' && value ? f.formatUserDateTime(value) : t('common.na');
        } else if (typeof value === 'boolean') {
            display[label] = value ? t('risk.values.yes') : t('risk.values.no');
        } else {
            display[label] = value;
        }
    }
    return display;
}

/** F43: el valor de mercado llega en divisa base (risk_service.py: value_base)
 *  y se mostraba como numero crudo; el sector llega en ingles y se pintaba tal
 *  cual. Formato monetario con la divisa base y sector con etiqueta ES. */
function positionValueText(t: TFunction, f: Formatters, position: DataRecord, baseCurrency?: string): string {
    const value = position.market_value;
    if (value === null || value === undefined || value === '') return t('common.na');
    const numeric = typeof value === 'number' ? value : Number(value);
    if (!Number.isFinite(numeric)) return t('common.na');
    return riskMoney(t, f, numeric, baseCurrency);
}

function positionSectorText(t: TFunction, position: DataRecord, locale: Locale): string {
    const sector = position.sector;
    if (sector === null || sector === undefined || sector === '') return t('common.na');
    return etiquetaSector(String(sector), locale);
}

function weightText(t: TFunction, f: Formatters, position: DataRecord): string {
    const weight = position.weight;
    if (typeof weight === 'number' && Number.isFinite(weight)) {
        const gross = f.formatPercent(weight, { fromRatio: true, digits: 2 });
        // Con deuda, el peso bruto esconde el apalancamiento: junto a él
        // va el peso sobre el patrimonio neto cuando difiere de verdad
        // (ASTS 61,2 % bruto = 106,2 % del neto).
        const weightNet = position.weight_net;
        if (typeof weightNet === 'number' && Number.isFinite(weightNet)
            && Math.abs(weightNet - weight) > 0.005) {
            return `${gross} · ${t('risk.positions.weightNet', {
                pct: f.formatPercent(weightNet, { fromRatio: true, digits: 1 }),
            })}`;
        }
        return gross;
    }
    return t('common.na');
}

/** Escenarios −20 %/−40 % y bloque de margen del backend, si vienen. */
function netRiskCard(t: TFunction, f: Formatters, dashboard: DataRecord | null, baseCurrency?: string) {
    if (!dashboard) return null;
    const grossPctNet = dashboard.gross_exposure_pct_net;
    const scenarios = Array.isArray(dashboard.scenarios)
        ? dashboard.scenarios.filter(isRecord)
        : [];
    const margin = isRecord(dashboard.margin) ? dashboard.margin : null;
    const debt = margin && typeof margin.debt === 'number' ? margin.debt : 0;
    if (typeof grossPctNet !== 'number' || scenarios.length === 0) return null;
    const wipeout = typeof dashboard.wipeout_shock_pct === 'number'
        ? formatWipeoutShock(f, Math.abs(dashboard.wipeout_shock_pct), 0)
        : null;
    return (
        <Card>
            <CardHeader className="border-b border-gray-700/50 pb-4">
                <CardTitle as="h2" className="text-lg font-semibold text-gray-100">
                    {t('risk.netRisk.title')}
                </CardTitle>
                <p className="mt-1 text-sm text-gray-400">
                    {t('risk.netRisk.exposure', {
                        grossPct: f.formatPercent(grossPctNet, { fromRatio: true, digits: 0 }),
                    })}
                    {debt > 0 && typeof dashboard.debt_pct_net === 'number'
                        ? ` · ${t('risk.netRisk.debt', {
                            debt: riskMoney(t, f, debt, baseCurrency),
                            debtPct: f.formatPercent(dashboard.debt_pct_net, { fromRatio: true, digits: 0 }),
                        })}`
                        : ''}
                </p>
            </CardHeader>
            <CardContent className="space-y-2 pt-4 text-sm text-gray-300" data-testid="risk-net-scenarios">
                {scenarios.map((scenario) => (
                    <p key={String(scenario.shock_pct)}>
                        {t('risk.netRisk.scenario', {
                            shock: f.formatPercent(Math.abs(scenario.shock_pct as number), { fromRatio: true, digits: 0 }),
                            netChange: f.formatPercent(scenario.net_change_pct as number, { fromRatio: true, digits: 1, signDisplay: 'always' }),
                            netAfter: riskMoney(t, f, scenario.net_after as number, baseCurrency),
                        })}
                    </p>
                ))}
                {wipeout !== null ? (
                    <p className="text-gray-400">
                        {wipeout.kind === 'interval'
                            ? t('risk.netRisk.wipeoutBelowPrecision', { limit: wipeout.upper })
                            : t('risk.netRisk.wipeout', { shock: wipeout.value })}
                    </p>
                ) : null}
                {debt > 0 ? (
                    // Un solo N/D honesto: sin requisito de mantenimiento ni
                    // tipo del bróker no hay distancia a margin call, buffer
                    // ni coste anual que calcular sin inventarlos.
                    <p className="text-gray-500">{t('risk.netRisk.marginUnknown')}</p>
                ) : null}
            </CardContent>
        </Card>
    );
}

/** Ticker de la posición, enlazado a su ficha de research si se puede resolver. */
function positionLink(position: DataRecord) {
    const ticker = position.ticker;
    const label = formatRecordValue(ticker);
    if (typeof ticker === 'string' && ticker.trim()) {
        const href = `/research/${encodeURIComponent(ticker.trim().toUpperCase())}`;
        return (
            <Link
                href={href}
                // Medido a 375 px (29-nov-2026): el area efectiva quedaba en
                // 18-52 x 34 px («V» apenas 18 px de ancho). En movil la caja
                // misma llega a 44x44 y el pseudo-elemento ya no hace falta.
                className="relative inline-flex items-center font-mono font-bold text-teal-300 before:absolute before:-inset-x-1 before:-inset-y-2 before:content-[''] hover:text-teal-200 hover:underline max-sm:min-h-11 max-sm:min-w-11 max-sm:justify-center max-sm:before:content-none"
            >
                {label}
            </Link>
        );
    }
    return <span className="font-mono text-gray-300">{label}</span>;
}

/** Identidad de la fila: el ticker es la clave real del holding (viene del
 *  join Position->Company de risk_service.py). El backend entrega las
 *  posiciones ordenadas por peso, así que el orden cambia en cada refresco:
 *  con `key={index}` React reutilizaba el nodo de otra fila. */
function positionKey(position: DataRecord): string {
    const ticker = typeof position.ticker === 'string' ? position.ticker.trim().toUpperCase() : '';
    if (ticker) return ticker;
    const name = typeof position.name === 'string' ? position.name.trim() : '';
    return name || `sin-ticker:${String(position.as_of ?? '')}`;
}

/** Identidad de la alerta: la regla (umbral) más el sujeto al que se aplica
 *  (ticker, o el mensaje cuando la alerta es de caja y no hay ticker). */
function alertKey(alert: DataRecord): string {
    const ticker = typeof alert.ticker === 'string' ? alert.ticker.trim().toUpperCase() : '';
    const subject = ticker || formatRecordValue(alert.message);
    return `${subject}#${String(alert.threshold ?? '')}`;
}

export default function RiskDashboardView({ initialDashboard, autoRefreshMinutes = null }: RiskDashboardViewProps) {
    const t = useT();
    const f = useFormat();
    const [dashboard, setDashboard] = useState(initialDashboard);
    const [refreshFailed, setRefreshFailed] = useState(false);
    // Sincroniza el snapshot si el servidor revalida: ajuste durante el
    // render, no efecto con setState síncrono.
    const [prevInitial, setPrevInitial] = useState(initialDashboard);
    if (prevInitial !== initialDashboard) {
        setPrevInitial(initialDashboard);
        setDashboard(initialDashboard);
        setRefreshFailed(false);
    }

    const activeSnapshot = useRef({ generation: 0, dashboard: initialDashboard });
    const inFlight = useRef<{ generation: number; promise: Promise<DataRecord | null> } | null>(null);
    useLayoutEffect(() => {
        activeSnapshot.current = { generation: activeSnapshot.current.generation + 1, dashboard: initialDashboard };
    }, [initialDashboard]);
    const refreshRef = useRef<(() => Promise<unknown>) | null>(null);
    useEffect(() => {
        if (!autoRefreshMinutes) return;
        const timer = window.setInterval(() => {
            if (document.visibilityState === 'visible') void refreshRef.current?.().catch(() => undefined);
        }, autoRefreshMinutes * 60_000);
        return () => window.clearInterval(timer);
    }, [autoRefreshMinutes]);
    const refreshDashboard = () => {
        const { generation } = activeSnapshot.current;
        if (inFlight.current?.generation === generation) return inFlight.current.promise;
        const currentSummary = () => humanizeRiskDashboard(t, f, headlineRecord(activeSnapshot.current.dashboard));
        const promise = getRiskDashboard().then((next) => {
            // RecordDetail updates from this callback as well as its props.
            // A superseded read must return the current summary, not null.
            if (activeSnapshot.current.generation !== generation) return currentSummary();
            const summary = humanizeRiskDashboard(t, f, headlineRecord(next));
            activeSnapshot.current.dashboard = next;
            setDashboard(next);
            setRefreshFailed(false);
            return summary;
        }).catch((error: unknown) => {
            if (activeSnapshot.current.generation !== generation) return currentSummary();
            // The previous calculation remains visible when a current read fails.
            setRefreshFailed(true);
            throw error;
        }).finally(() => {
            if (inFlight.current?.promise === promise) inFlight.current = null;
        });
        inFlight.current = { generation, promise };
        return promise;
    };
    useEffect(() => { refreshRef.current = refreshDashboard; });
    const dataAsOf = typeof dashboard?.data_as_of === 'string'
        ? f.formatUserDateTime(dashboard.data_as_of, undefined, '')
        : '';
    const positions = extractPositions(dashboard);
    const alerts = extractAlerts(dashboard);
    // El servicio excluye las posiciones sin FX o en suspenso antes de
    // sumar. Incluso con ambos totales a cero puede haber inversiones.
    const missingFx = dashboard?.status === 'incomplete_fx'
        || (Array.isArray(dashboard?.missing_fx) && dashboard.missing_fx.length > 0);
    const heldValuations = dashboard?.status === 'incomplete_valuation'
        || (Array.isArray(dashboard?.valuation_hold) && dashboard.valuation_hold.length > 0);
    const isEmptyPortfolio = dashboard?.status === 'ok' && !missingFx && !heldValuations
        && Array.isArray(dashboard.positions) && dashboard.positions.length === 0
        && dashboard.total_value === 0 && dashboard.equity_value === 0;
    const highAlerts = alerts.filter(alert => alert.severity === 'high').length;
    const weightLabel = dashboard?.weight_basis === 'gross_equity'
        ? t('risk.positions.weightGross')
        : ['total_with_cash', 'with_cash'].includes(String(dashboard?.weight_basis))
            ? t('risk.positions.weightWithCash')
            : t('risk.positions.weightUnknown');
    // F43: misma regla que en el resumen - la divisa base viene del dashboard.
    const baseCurrency = riskBaseCurrency(dashboard);

    return (
        <div className="grid gap-6">
            {refreshFailed && (
                <p data-testid="risk-refresh-failed" role="status" className="rounded-xl border border-gray-700/60 bg-gray-800/20 p-4 text-sm text-gray-300">
                    {t('ui.system.failedDetail')}{dataAsOf ? ` ${t('risk.labels.dataAsOf')}: ${dataAsOf}.` : ''}
                </p>
            )}
            <Card>
                <CardHeader className="border-b border-gray-700/50 pb-4">
                    <div className="flex items-center gap-3">
                        <Gauge className="h-5 w-5 text-teal-400" aria-hidden="true" />
                        <div>
                            <CardTitle as="h2" className="text-lg font-semibold text-gray-100">
                                {t('risk.alerts.title')}
                            </CardTitle>
                            {alerts.length > 0 ? <p className="mt-1 text-sm text-gray-400">{f.formatCount(alerts.length, t('risk.alerts.totalOne'), t('risk.alerts.totalMany'))}{highAlerts > 0 ? ` · ${f.formatCount(highAlerts, t('risk.alerts.highOne'), t('risk.alerts.highMany'))}` : ''}</p> : null}
                        </div>
                    </div>
                </CardHeader>
                <CardContent className="pt-4">
                    {alerts.length === 0 ? (
                        <p className="py-6 text-center text-sm text-gray-500">
                            {dashboard?.status === 'ok'
                                ? t('risk.alerts.emptyOk')
                                : t('risk.alerts.emptyIncomplete')}
                        </p>
                    ) : (
                        <div className="space-y-3">
                            {alerts.map((alert) => (
                                <div className="rounded-md border border-gray-700/60 bg-black/20 p-3" key={alertKey(alert)}>
                                    <div className="flex flex-wrap items-center gap-2">
                                        <Badge variant="outline">{etiquetaSeveridad(formatRecordValue(alert.severity), f.locale)}</Badge>
                                        <span className="text-sm text-gray-200">{riskAlertText(formatRecordValue(alert.message, t, f.locale === 'en' ? 'en' : undefined), f.locale, t)}</span>
                                    </div>
                                    <p className="mt-2 text-xs leading-5 text-gray-400">{thresholdExplanation(t, alert)}</p>
                                </div>
                            ))}
                        </div>
                    )}
                </CardContent>
            </Card>

            {netRiskCard(t, f, dashboard, baseCurrency)}

            <RecordDetail
                title={t('risk.summary.title')}
                titleAs="h2"
                icon={<Gauge className="h-5 w-5 text-teal-400" aria-hidden="true" />}
                record={humanizeRiskDashboard(t, f, headlineRecord(dashboard))}
                fetchRecord={refreshDashboard}
                maxKeys={32}
                hiddenKeys={['trace']}
                // El valor ya está localizado: no renormalizar como porcentaje español.
                formatColumns={{ [t('risk.labels.wipeoutShock')]: (value) => String(value) }}
                emptyMessage={t('risk.summary.empty')}
            />

            <Card>
                <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-x-3 space-y-0 border-b border-gray-700/50 pb-4">
                    <div className="flex items-center gap-3">
                        <Briefcase className="h-5 w-5 text-teal-400" aria-hidden="true" />
                        <div>
                            <CardTitle as="h2" className="text-lg font-semibold text-gray-100">
                                {t('risk.positions.title')}
                            </CardTitle>
                        </div>
                    </div>
                    <Link
                        href="/portfolio"
                        className="inline-flex min-h-11 items-center whitespace-nowrap px-3 text-sm font-semibold text-teal-300 hover:text-teal-200"
                    >
                        {t('risk.positions.viewPortfolio')}
                    </Link>
                </CardHeader>
                <CardContent className="pt-4">
                    {isEmptyPortfolio ? (
                        <div className="py-8 text-center text-sm text-gray-400">
                            <p>{t('risk.positions.emptyPortfolio')}</p>
                            <Link
                                href="/portfolio?anadir=1"
                                className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20"
                            >
                                {t('risk.positions.addInvestment')}
                            </Link>
                        </div>
                    ) : positions.length === 0 ? (
                        <div role="status" className="space-y-1 py-6 text-center text-sm text-gray-400">
                            <p>{t('risk.positions.empty')}</p>
                            {missingFx && <p>{t('risk.status.incompleteFx')}</p>}
                            {heldValuations && <p>{t('risk.status.incompleteValuation')}</p>}
                        </div>
                    ) : (
                        <>
                            {/* Escritorio: tabla completa, con la región de scroll enfocada por teclado */}
                            <div className="hidden overflow-x-auto md:block">
                                <Table regionLabel={t('risk.positions.tableRegion')}>
                                    <TableCaption className="sr-only">{t('risk.positions.tableCaption')}</TableCaption>
                                    <TableHeader>
                                        <TableRow className="border-gray-700 hover:bg-transparent">
                                            <TableHead className="text-xs font-semibold uppercase text-gray-500">{t('risk.positions.colTicker')}</TableHead>
                                            <TableHead className="text-xs font-semibold uppercase text-gray-500">{t('risk.positions.colName')}</TableHead>
                                            <TableHead className="text-xs font-semibold uppercase text-gray-500">{t('risk.positions.colSector')}</TableHead>
                                            <TableHead className="text-right text-xs font-semibold uppercase text-gray-500">{t('risk.positions.colValue')}</TableHead>
                                            <TableHead className="text-right text-xs font-semibold uppercase text-gray-500">{weightLabel}</TableHead>
                                        </TableRow>
                                    </TableHeader>
                                    <TableBody>
                                        {positions.map((position) => (
                                            <TableRow key={positionKey(position)} className="border-gray-700/50">
                                                <TableCell>{positionLink(position)}</TableCell>
                                                <TableCell className="text-sm text-gray-300">
                                                    {formatRecordValue(position.name)}
                                                </TableCell>
                                                <TableCell className="text-sm text-gray-400">
                                                    {positionSectorText(t, position, f.locale)}
                                                </TableCell>
                                                <TableCell className="text-right text-sm text-gray-200">
                                                    {positionValueText(t, f, position, baseCurrency)}
                                                </TableCell>
                                                <TableCell className="text-right text-sm font-semibold text-gray-100">
                                                    {weightText(t, f, position)}
                                                </TableCell>
                                            </TableRow>
                                        ))}
                                    </TableBody>
                                </Table>
                            </div>
                            {/* Móvil: cards equivalentes, sin scroll horizontal */}
                            <ul className="space-y-3 md:hidden">
                                {positions.map((position) => (
                                    <li className="min-w-0 rounded-xl border border-gray-700/50 bg-gray-800/40 p-4" key={positionKey(position)}>
                                        {positionLink(position)}
                                        <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2">
                                            <div className="min-w-0">
                                                <dt className="text-xs uppercase tracking-wide text-gray-500">{t('risk.positions.colName')}</dt>
                                                <dd className="break-words text-sm text-gray-300">{formatRecordValue(position.name)}</dd>
                                            </div>
                                            <div className="min-w-0">
                                                <dt className="text-xs uppercase tracking-wide text-gray-500">{t('risk.positions.colSector')}</dt>
                                                <dd className="break-words text-sm text-gray-400">{positionSectorText(t, position, f.locale)}</dd>
                                            </div>
                                            <div className="min-w-0">
                                                <dt className="text-xs uppercase tracking-wide text-gray-500">{t('risk.positions.colValue')}</dt>
                                                <dd className="break-words text-right text-sm text-gray-200">{positionValueText(t, f, position, baseCurrency)}</dd>
                                            </div>
                                            <div className="min-w-0">
                                                <dt className="text-xs uppercase tracking-wide text-gray-500">{weightLabel}</dt>
                                                <dd className="break-words text-right text-sm font-semibold text-gray-100">{weightText(t, f, position)}</dd>
                                            </div>
                                        </dl>
                                    </li>
                                ))}
                            </ul>
                        </>
                    )}
                </CardContent>
            </Card>
        </div>
    );
}
