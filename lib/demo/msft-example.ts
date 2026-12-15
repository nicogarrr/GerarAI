/**
 * Datos del ejemplo público de investigación (`/ejemplo`).
 *
 * De dónde sale cada cifra: API pública `companyfacts` de SEC EDGAR
 * (https://www.sec.gov/edgar/sec-api-documentation), concepto XBRL us-gaap
 * EXACTO citado en cada entrada. Nada se calcula ni se estima aquí: el
 * ejemplo enseña datos oficiales con su fuente y fecha, y declara SIN_DATOS
 * lo que la página pública no puede ofrecer con honestidad (cotización en
 * tiempo real, valoración DCF, tesis), en vez de inventarlo.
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

/** Acciones en circulación: dato puntual del 10-Q (portada), no del 10-K. */
export const MSFT_DEMO_SHARES = {
    concept: 'EntityCommonStockSharesOutstanding',
    value: 7_426_194_552,
    asOf: '2026-10-22',
    filed: MSFT_DEMO_10Q_FILED,
    form: '10-Q' as const,
    accession: '0001193125-26-436133',
    sourceUrl: MSFT_DEMO_10Q_URL,
};
