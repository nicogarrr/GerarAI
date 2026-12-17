/**
 * Datos del ejemplo público de investigación (`/ejemplo`).
 *
 * De dónde sale cada cifra oficial: API pública `companyfacts` de SEC EDGAR
 * (https://www.sec.gov/edgar/sec-api-documentation), concepto XBRL us-gaap
 * EXACTO citado en cada entrada. Las únicas cifras calculadas son las de
 * `MSFT_DEMO_DERIVED` (FCF y márgenes), derivadas en código de esas cifras
 * oficiales con la fórmula a la vista y etiquetadas como calculadas en la
 * página, nunca como oficiales. El ejemplo declara SIN_DATOS lo que la
 * página pública no puede ofrecer con honestidad (cotización en tiempo
 * real, valoración DCF, tesis), en vez de inventarlo.
 *
 * Por qué una foto fija y no datos en vivo: los planes gratuitos de los
 * proveedores de mercado (Finnhub, FMP) son de uso personal y no permiten
 * redistribución; las filings de la SEC sí son públicas y reutilizables.
 * La foto se revisó el 2026-12-15 contra EDGAR; para actualizarla hay que
 * volver a leer companyfacts y cambiar los valores y fechas a la vez.
 *
 * Módulo puro (sin alias `@/`, sin APIs de Next/Node): lo prueba
 * `tests/unit/demo/msft-example.test.ts`.
 */

export type DemoPeriodKind = 'duration' | 'instant';

export interface DemoFigure {
    /** Clave i18n de la etiqueta, bajo `landing.demoExample.figures.*`. */
    labelKey: string;
    /** Concepto XBRL us-gaap tal cual lo publica la SEC. */
    concept: string;
    /** Valor en USD tal como consta en la filing. */
    value: number;
    /** 'duration': flujo del ejercicio; 'instant': saldo a fecha de cierre. */
    periodKind: DemoPeriodKind;
    /** Inicio del periodo (ISO) en flujos; null en saldos. */
    periodStart: string | null;
    /** Cierre del periodo o fecha del saldo (ISO). */
    periodEnd: string;
    /** Fecha de presentación de la filing (ISO). */
    filed: string;
    form: '10-K' | '10-Q';
    accession: string;
    /** Documento primario de la filing en sec.gov (https verificado). */
    sourceUrl: string;
}

export interface DemoCompany {
    name: string;
    ticker: string;
    exchange: string;
    currency: 'USD';
    cik: string;
}

const TEN_K_ACCESSION = '0001193125-26-323660';
const TEN_K_URL =
    'https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm';
const TEN_K_FILED = '2026-07-29';
const FY_START = '2025-07-01';
const FY_END = '2026-06-30';

export const MSFT_DEMO_COMPANY: DemoCompany = {
    name: 'Microsoft Corporation',
    ticker: 'MSFT',
    exchange: 'Nasdaq',
    currency: 'USD',
    cik: '789019',
};

/** Índice de la filing 10-K (lista de documentos), para la sección Fuentes. */
export const MSFT_DEMO_FILING_INDEX_URL =
    'https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/0001193125-26-323660-index.htm';

/** 10-Q del primer trimestre del FY2027: de ahí salen las acciones en circulación. */
export const MSFT_DEMO_10Q_URL =
    'https://www.sec.gov/Archives/edgar/data/789019/000119312526436133/msft-20260930.htm';
export const MSFT_DEMO_10Q_FILED = '2026-10-28';

/** Cifras del 10-K del ejercicio cerrado el 2026-06-30 (presentado 2026-07-29). */
export const MSFT_DEMO_FIGURES: readonly DemoFigure[] = [
    {
        labelKey: 'revenue',
        concept: 'RevenueFromContractWithCustomerExcludingAssessedTax',
        value: 331_839_000_000,
        periodKind: 'duration',
        periodStart: FY_START,
        periodEnd: FY_END,
        filed: TEN_K_FILED,
        form: '10-K',
        accession: TEN_K_ACCESSION,
        sourceUrl: TEN_K_URL,
    },
    {
        labelKey: 'grossProfit',
        concept: 'GrossProfit',
        value: 225_465_000_000,
        periodKind: 'duration',
        periodStart: FY_START,
        periodEnd: FY_END,
        filed: TEN_K_FILED,
        form: '10-K',
        accession: TEN_K_ACCESSION,
        sourceUrl: TEN_K_URL,
    },
    {
        labelKey: 'operatingIncome',
        concept: 'OperatingIncomeLoss',
        value: 155_237_000_000,
        periodKind: 'duration',
        periodStart: FY_START,
        periodEnd: FY_END,
        filed: TEN_K_FILED,
        form: '10-K',
        accession: TEN_K_ACCESSION,
        sourceUrl: TEN_K_URL,
    },
    {
        labelKey: 'netIncome',
        concept: 'NetIncomeLoss',
        value: 133_749_000_000,
        periodKind: 'duration',
        periodStart: FY_START,
        periodEnd: FY_END,
        filed: TEN_K_FILED,
        form: '10-K',
        accession: TEN_K_ACCESSION,
        sourceUrl: TEN_K_URL,
    },
    {
        labelKey: 'operatingCashFlow',
        concept: 'NetCashProvidedByUsedInOperatingActivities',
        value: 182_935_000_000,
        periodKind: 'duration',
        periodStart: FY_START,
        periodEnd: FY_END,
        filed: TEN_K_FILED,
        form: '10-K',
        accession: TEN_K_ACCESSION,
        sourceUrl: TEN_K_URL,
    },
    {
        labelKey: 'capex',
        concept: 'PaymentsToAcquirePropertyPlantAndEquipment',
        value: 115_948_000_000,
        periodKind: 'duration',
        periodStart: FY_START,
        periodEnd: FY_END,
        filed: TEN_K_FILED,
        form: '10-K',
        accession: TEN_K_ACCESSION,
        sourceUrl: TEN_K_URL,
    },
    {
        labelKey: 'assets',
        concept: 'Assets',
        value: 758_376_000_000,
        periodKind: 'instant',
        periodStart: null,
        periodEnd: FY_END,
        filed: TEN_K_FILED,
        form: '10-K',
        accession: TEN_K_ACCESSION,
        sourceUrl: TEN_K_URL,
    },
] as const;

/** Acciones en circulación (NO diluidas): dato puntual del 10-Q (portada), no del 10-K. */
export const MSFT_DEMO_SHARES = {
    concept: 'EntityCommonStockSharesOutstanding',
    /** Número de acciones (unidad: acciones, no millones). */
    value: 7_426_194_552,
    unit: 'shares' as const,
    asOf: '2026-10-22',
    filed: MSFT_DEMO_10Q_FILED,
    form: '10-Q' as const,
    accession: '0001193125-26-436133',
    sourceUrl: MSFT_DEMO_10Q_URL,
};

/**
 * Acciones diluidas: media ponderada del ejercicio FY2026 según la cuenta de
 * resultados del 10-K, que las publica EN MILLONES («in millions, except per
 * share amounts»): 7.453 millones de acciones diluidas. Es la cifra que
 * corresponde a un valor por acción; no confundir con las acciones en
 * circulación puntuales de la portada del 10-Q (`MSFT_DEMO_SHARES`).
 */
export const MSFT_DEMO_DILUTED_SHARES = {
    concept: 'WeightedAverageNumberOfDilutedSharesOutstanding',
    /** Millones de acciones diluidas (media ponderada del ejercicio). */
    valueMillions: 7_453,
    unit: 'millionsOfShares' as const,
    periodStart: FY_START,
    periodEnd: FY_END,
    filed: TEN_K_FILED,
    form: '10-K' as const,
    accession: TEN_K_ACCESSION,
    sourceUrl: TEN_K_URL,
};

function figureValue(labelKey: string): number {
    const figure = MSFT_DEMO_FIGURES.find((f) => f.labelKey === labelKey);
    if (!figure) throw new Error(`msft-example: falta la cifra oficial ${labelKey}`);
    return figure.value;
}

const revenue = figureValue('revenue');
const operatingCashFlow = figureValue('operatingCashFlow');
const capex = figureValue('capex');
/** FCF = efectivo operativo − capex (pagos para adquirir inmovilizado). */
const freeCashFlow = operatingCashFlow - capex;

/**
 * Derivados CALCULADOS en código desde las cifras oficiales del mismo 10-K
 * (ejercicio cerrado el 2026-06-30): no son conceptos XBRL ni cifras
 * publicadas por Microsoft. Márgenes = cifra / ingresos del ejercicio.
 * Son los insumos que alimentan un DCF (FCF y margen FCF); en ese DCF el
 * valor terminal crece el FCF del último año explícito al crecimiento
 * TERMINAL, no al crecimiento explícito: TV = FCF_n·(1+g)/(WACC−g).
 */
export const MSFT_DEMO_DERIVED = {
    currency: MSFT_DEMO_COMPANY.currency,
    freeCashFlow,
    margins: {
        gross: figureValue('grossProfit') / revenue,
        operating: figureValue('operatingIncome') / revenue,
        net: figureValue('netIncome') / revenue,
        freeCashFlow: freeCashFlow / revenue,
    },
    /** FCF por acción diluida (USD/acción), con las diluidas en millones. */
    freeCashFlowPerDilutedShare: freeCashFlow / (MSFT_DEMO_DILUTED_SHARES.valueMillions * 1_000_000),
    periodStart: FY_START,
    periodEnd: FY_END,
    filed: TEN_K_FILED,
    form: '10-K' as const,
    sourceUrl: TEN_K_URL,
};
