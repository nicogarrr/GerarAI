/**
 * Etiquetas en español para las métricas canónicas del backend (F321).
 *
 * Cobertura: claves de FinancialFact (ingesta SEC/ESEF/FMP + derivadas en
 * financial_ingestion_service.py) y de CalculatedMetric
 * (metric_calculation_service.py). La ficha las mostraba en snake_case crudo
 * («net_debt_to_ebitda»). Si el backend añade una clave nueva, el fallback
 * la humaniza (guiones bajos -> espacios) en vez de ocultarla.
 */
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { METRIC_LABELS_EN } from './metric-labels-en.ts';

// @ts-expect-error TS5097: node strip-types imports require the extension.
import { createTranslator } from '../i18n/translate.ts';
export const METRIC_LABELS: Record<string, string> = {
    market_cap: 'Capitalización bursátil',
    // Screener conectado (screener_context_metrics.py).
    margen_seguridad: 'Margen de seguridad (descuento sobre valor justo, (V−P)/V)',
    valor_justo_inferido: 'valor justo inferido por múltiplos de comparables (confianza baja, supuestos a la vista)',
    tiene_tesis: 'Tiene tesis (1 = sí, 0 = no)',
    tesis_publicada: 'Tesis publicada (1 = sí, 0 = no)',
    nivel_dca: 'Nivel DCA (4 = 4X … 1 = 1X; −1/−2 = recorte)',
    roce: 'Rentabilidad del capital empleado (ROCE)',
    incremental_roic: 'ROIC incremental',
    stock_based_compensation: 'Remuneración en acciones',
    owner_earnings: 'Beneficio del propietario',
    fcf_before_growth_capex: 'FCF antes de gasto de crecimiento (estimado)',
    estimated_growth_capex: 'capex de crecimiento estimado',

    // Hechos canónicos (financial_ingestion_service.py)
    revenue: 'Ingresos',
    gross_profit: 'Beneficio bruto',
    operating_income: 'Resultado de explotación',
    income_before_tax: 'Beneficio antes de impuestos',
    income_tax_expense: 'Gasto por impuesto sobre beneficios',
    interest_expense: 'Gastos financieros',
    net_income: 'Beneficio neto',
    ebitda: 'EBITDA',
    eps_diluted: 'BPA diluido',
    eps_basic: 'BPA básico',
    shares_diluted: 'Acciones diluidas (media)',
    shares_basic_derived: 'Acciones básicas medias (derivadas, aprox.)',
    shares_outstanding: 'Acciones en circulación',
    'shares outstanding': 'Acciones en circulación',
    total_assets: 'Activos totales',
    total_liabilities: 'Pasivos totales',
    total_equity: 'Patrimonio neto',
    total_debt: 'Deuda total',
    net_debt: 'Deuda neta',
    minority_interest: 'Intereses minoritarios',
    preferred_stock: 'Acciones preferentes',
    market_price: 'Precio de mercado',
    cash_and_equivalents: 'Efectivo y equivalentes',
    goodwill: 'Fondo de comercio',
    intangible_assets: 'Activos intangibles',
    operating_lease_liabilities: 'Pasivos por arrendamientos operativos',
    operating_cash_flow: 'Flujo de caja operativo',
    capital_expenditure: 'Inversión de capital (CapEx)',
    depreciation_amortization: 'Depreciación y amortización',
    depreciation_and_amortization: 'Depreciación y amortización',
    maintenance_capex: 'Capex de mantenimiento',
    normalized_working_capital: 'Capital circulante normalizado',
    change_in_working_capital: 'Variación del capital circulante (flujo de caja)',
    free_cash_flow: 'Flujo de caja libre',
    dividends_paid: 'Dividendos pagados',
    common_stock_repurchased: 'Recompra de acciones propias',
    common_stock_issued: 'Emisión de acciones ordinarias',
    'common stock issued': 'Emisión de acciones ordinarias',
    products_revenue: 'Ingresos por productos',
    'products revenue': 'Ingresos por productos',
    services_revenue: 'Ingresos por servicios',
    'services revenue': 'Ingresos por servicios',
    capex_to_revenue: 'Capex sobre ingresos',
    shares_cagr: 'Crecimiento de acciones (CAGR)',
    fcf_margin: 'Margen FCF',
    gross_margin: 'Margen bruto',
    operating_margin: 'Margen operativo',
    net_margin: 'Margen neto',
    effective_tax_rate: 'Tipo impositivo efectivo',
    debt_to_equity: 'Deuda / patrimonio',
    revenue_growth: 'Crecimiento de ingresos',
    eps: 'BPA',
    fcf_per_share: 'Flujo de caja libre por acción',
    approval_probability: 'probabilidad de aprobación',
    cash_runway: 'autonomía de caja',
    dilution_risk: 'riesgo de dilución',
    regulatory_risk: 'riesgo regulatorio',
    roe_5y: 'ROE (5 años)',
    roa_5y: 'ROA (5 años)',
    owner_earnings_5y: 'Beneficio del propietario (5 años)',
    capex_to_da_5y: 'CapEx / depreciación y amortización (5 años)',
    quality_moat_score: 'Marco de calidad',
    quality_moat_score_v2: 'Marco de calidad ampliado',
    // Insumos de Piotroski / Altman (financial_health.py)
    long_term_debt: 'Deuda a largo plazo',
    current_assets: 'Activo corriente',
    current_liabilities: 'Pasivo corriente',
    retained_earnings: 'Beneficios retenidos',
    // Métricas calculadas (metric_calculation_service.py)
    roic: 'ROIC',
    roic_adjusted: 'ROIC ajustado',
    roe: 'ROE',
    roa: 'ROA',
    fcf_conversion: 'Conversión de FCF',
    net_debt_to_ebitda: 'Deuda neta / EBITDA',
    asset_life: 'Vida útil media de los activos',
    gross_investment: 'Inversión bruta',
    inflation_adjusted_gross_cash_flow: 'Flujo de caja bruto ajustado por inflación',
    non_depreciating_assets: 'Activos no depreciables',
    terminal_non_depreciating_assets: 'Activos no depreciables (terminal)',
    fcf_margin_5y: 'Margen FCF (5 años)',
    net_margin_5y: 'Margen neto (5 años)',
    wacc: 'Coste del capital (WACC)',
    cfroi: 'Rentabilidad del capital en caja (CFROI)',
    cfroi_approx: 'Rentabilidad del capital en caja aproximada (CFROI)',
    // Drivers, KPIs y entradas del modelo a largo plazo (long_term_model_service)
    traceable_wacc: 'coste del capital (WACC) con fuente trazable',
    no_revenue_reported: 'ingresos reportados (empresa sin ingresos: el DCF no aplica)',
    annual_revenue_missing: 'ingresos anuales (solo hay datos trimestrales)',
    revenue_history_two_periods: 'historial de ingresos de dos periodos',
    normalized_fcf_margin: 'margen FCF normalizado',
    price: 'precio',
    volume: 'volumen',
    mix: 'mezcla de producto',
    organic_growth: 'crecimiento orgánico',
    FCF_margin: 'margen FCF',
    ROIC: 'ROIC',
    share_count: 'número de acciones',
    working_capital: 'capital circulante',
    terminal_growth: 'crecimiento terminal',
    addressable_subscribers: 'suscriptores direccionables',
    capacity_per_satellite: 'capacidad por satélite',
    monthly_arpu: 'ingreso medio mensual por usuario (ARPU)',
    normalized_fcf_or_fcf_margin: 'FCF normalizado o margen FCF',
    penetration: 'penetración',
    price_per_gb: 'precio por GB',
    revenue_share: 'reparto de ingresos',
    satellites: 'satélites',
    utilization: 'utilización',
    // Modelos de holding, SaaS y gestoras (missing_inputs de los motores)
    asset_value: 'valor de los activos',
    aum: 'activos bajo gestión (AUM)',
    fee_rate: 'tasa de comisión',
    holdco_debt: 'deuda de la holding',
    holding_company_discount: 'descuento de holding',
    nav: 'valor liquidativo (NAV)',
    book_value_growth: 'Crecimiento del valor contable',
    non_negative_fcf_margin: 'margen FCF no negativo',
    cost_of_equity_above_book_value_growth: 'coste del capital propio por encima del crecimiento del valor contable',
    arpu: 'ingreso medio por usuario (ARPU)',
    arr: 'ARR (ingresos recurrentes anuales)',
    cloud_cost: 'coste de nube',
    customers: 'clientes',
    retention: 'retención',
    // Entradas pendientes de los motores y del modelo a largo plazo que la
    // ficha pinta con termLabel (guard: scripts/missing-inputs-i18n-guard.test.ts)
    adr_ratio: 'ratio ADR (acciones ordinarias por ADR)',
    price_basis_after_split: 'cierre posterior al split (el último guardado es anterior y su base no se puede saber)',
    fiscal_year: 'ejercicio fiscal',
    maintenance_capex_or_capital_expenditure: 'capex de mantenimiento o CapEx total',
    m_and_a_purchase_price_and_post_deal_returns: 'precio pagado en adquisiciones (M&A) y su rentabilidad posterior',
    free_cash_flow_or_fcf_margin: 'flujo de caja libre o margen FCF',
    single_reporting_currency: 'una única divisa de reporte en los hechos',
    dividend_per_share_or_payout_ratio: 'dividendo por acción o ratio de reparto (payout)',
    delta_total_debt_or_total_debt_pair: 'variación de la deuda total (o deuda total de dos ejercicios)',
    delta_working_capital_or_working_capital_pair: 'variación del capital circulante (o capital circulante de dos ejercicios)',
    production_volume_or_sales_volume: 'volumen de producción o de ventas',
    cash_cost_per_unit: 'coste en efectivo por unidad',
    realized_or_spot_commodity_price: 'precio realizado o spot de la materia prima',
    commodity_earnings_multiple: 'múltiplo de beneficios del sector',
    consistent_period_volume_cost_price: 'volumen, coste y precio del mismo periodo',
    valid_effective_tax_rate_and_commodity_earnings_multiple: 'tipo impositivo efectivo y múltiplo de beneficios válidos',
    valid_shares_and_cost_of_equity_spread: 'acciones y diferencial sobre el coste del capital propio válidos',
    positive_cap_rate_and_shares: 'cap rate positivo y número de acciones',
    consistent_segment_periods: 'segmentos del mismo periodo',
    consistent_nav_and_shares_period: 'NAV y acciones del mismo periodo',
    tam_or_sector_revenue: 'TAM o ingresos del sector',
    market_growth: 'crecimiento del mercado',
    som_or_captureable_market: 'mercado capturable (SOM)',
    future_market_or_base_revenue: 'mercado futuro o ingresos del escenario base',
    'segment_*_operating_metric': 'métrica operativa por segmento',
    'segment_*_valuation_multiple': 'múltiplo de valoración por segmento',
};

/** Etiqueta de una métrica (ES por defecto); humaniza la clave si es desconocida. */
export function metricLabel(metric: string, locale: 'es' | 'en' = 'es'): string {
    const t = createTranslator(locale);
    switch (metric) {
        // Overlays de ProPicks (lib/utils/propicksSignals.ts): sin estos
        // casos, el fallback devolvia la clave cruda («ov revisiones» en la
        // linea «Fuente:» del rebalanceo, vivo A12).
        case 'ov_revisiones': return t('researchShared.missingMetricLabels.ovRevisiones');
        case 'ov_insider': return t('researchShared.missingMetricLabels.ovInsider');
        case 'ov_shortInterest': return t('researchShared.missingMetricLabels.ovShortInterest');
        case 'ov_vix': return t('researchShared.missingMetricLabels.ovVix');
        case 'revenue_cagr': return t('researchShared.missingMetricLabels.revenueCagr');
        case 'spread_cfroi_wacc': return t('researchShared.missingMetricLabels.spreadCfroiWacc');
        case 'net_debt_at_target_value': return t('researchShared.missingMetricLabels.netDebtAtTargetValue');
        case 'total_debt_or_complete_components': return t('researchShared.missingMetricLabels.totalDebtOrCompleteComponents');
        case 'cost_of_debt': return t('researchShared.missingMetricLabels.costOfDebt');
        case 'tax_rate': return t('researchShared.missingMetricLabels.taxRate');
        case 'ebitda_margin': return t('researchShared.missingMetricLabels.ebitdaMargin');
        case 'price_to_book': return t('researchShared.missingMetricLabels.priceToBook');
        case 'dividend_yield_ttm': return t('researchShared.missingMetricLabels.dividendYieldTtm');
        case 'beta': return t('researchShared.missingMetricLabels.beta');
        case 'risk_free_rate': return t('researchShared.missingMetricLabels.riskFreeRate');
        case 'equity_risk_premium': return t('researchShared.missingMetricLabels.equityRiskPremium');
        case 'country_risk_premium': return t('researchShared.missingMetricLabels.countryRiskPremium');
        case 'momentum_12m': return t('researchShared.missingMetricLabels.momentum12m');
        case 'momentum_6m': return t('researchShared.missingMetricLabels.momentum6m');
        case 'momentum_12_1': return t('researchShared.missingMetricLabels.momentum121');
        case 'standard_dcf': return t('researchShared.missingMetricLabels.standardDcf');
        case 'acquisitions': return t('researchShared.missingMetricLabels.acquisitions');
        case 'backlog': return t('researchShared.missingMetricLabels.backlog');
        case 'finance_income_cost':
        case 'finance income cost':
            return t('researchShared.missingMetricLabels.financeIncomeCost');
        case 'finance_lease_additions':
        case 'finance lease additions':
            return t('researchShared.missingMetricLabels.financeLeaseAdditions');
        case 'lease_liabilities_current':
        case 'lease liabilities current':
            return t('researchShared.missingMetricLabels.leaseLiabilitiesCurrent');
        case 'lease_liabilities_noncurrent':
        case 'lease liabilities noncurrent':
            return t('researchShared.missingMetricLabels.leaseLiabilitiesNoncurrent');
        case 'net_income_minority':
        case 'net income minority':
            return t('researchShared.missingMetricLabels.netIncomeMinority');
        case 'net_income_total':
        case 'net income total':
            return t('researchShared.missingMetricLabels.netIncomeTotal');
        case 'shares_repurchased':
        case 'shares repurchased':
            return t('researchShared.missingMetricLabels.sharesRepurchased');
        case 'short_term_investments':
        case 'short term investments':
            return t('researchShared.missingMetricLabels.shortTermInvestments');
        case 'backlog conversion':
        case 'backlog_conversion':
            return t('researchShared.missingMetricLabels.backlogConversion');
        case 'revenue timing':
        case 'revenue_timing':
            return t('researchShared.missingMetricLabels.revenueTiming');
        case 'operating leverage':
        case 'operating_leverage':
            return t('researchShared.missingMetricLabels.operatingLeverage');
        case 'churn':
            return t('researchShared.missingMetricLabels.churn');
        case 'capex':
            return t('researchShared.missingMetricLabels.capex');
        case 'revenue_growth_3y':
            return t('researchShared.missingMetricLabels.revenueGrowth3y');
    }
    const table = locale === 'en' ? METRIC_LABELS_EN : METRIC_LABELS;
    const known = (Object.hasOwn(table, metric) ? table[metric] : null) ?? (Object.hasOwn(table, metric.toLowerCase()) ? table[metric.toLowerCase()] : null);
    if (known) return known;
    // «segment_3_operating_metric» / «segment_2_valuation_multiple»
    // (sotp_methodology_service): métrica operativa y múltiplo de cada
    // segmento del SOTP. La superficie exacta de la auditoría 7 no quedó
    // localizada en el frontend; el mapeo cubre el camino compartido
    // de etiquetas de métricas.
    const segment = /^segment_(\d+)_(operating_metric|valuation_multiple)$/.exec(metric);
    if (segment) {
        return segment[2] === 'operating_metric'
            ? t('researchShared.missingMetricLabels.segmentOperatingMetric', { segment: segment[1] })
            : t('researchShared.missingMetricLabels.segmentValuationMultiple', { segment: segment[1] });
    }
    // «fx_rate:CNY/USD» (valuation_service, DCF inverso): el tipo de cambio
    // que falta entre la divisa de reporte y la del listado.
    const fx = /^fx_rate:([a-z]{3})\/([a-z]{3})$/i.exec(metric);
    if (fx) return `${locale === 'en' ? 'exchange rate' : 'tipo de cambio'} ${fx[1].toUpperCase()}/${fx[2].toUpperCase()}`;
    return metric.replaceAll('_', ' ');
}
