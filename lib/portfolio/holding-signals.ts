// @ts-expect-error TS5097: explicit extension for the node strip-types guards.
import { fairValueWarnings } from '../research/fair-value-warnings.ts';
// @ts-expect-error TS5097: extension explicita para node --experimental-strip-types (scripts/holding-signals.test.ts, sin alias «@/»).
import { chartPriceUnit } from '../market/chart-price-units.ts';

// Nivel DCA y valor justo por posición: mapeo PURO (sin red) para cartera e inicio.
//
// - Valor justo: el ÚNICO del backend (/api/valuation/fair-value, tesis o motor)
//   con su etiqueta de procedencia; la misma cifra que la watchlist.
// - Nivel DCA: /api/watchlist/dca-signals del motor DCA. Si el endpoint no existe
//   todavía (motor sin mergear) o falla, se degrada a «sin nivel»: nunca se
//   inventa un nivel.

export type FairValueSource = 'tesis' | 'motor' | 'motor_orientativo';

export type FairValuePlausibilityWarning = {
    /** Mensaje del motor (message_es), tal cual; nunca se reconstruye. */
    message: string;
    ratioToPrice: number | null;
    band: [number, number] | null;
};

export type HoldingFairValue = {
    warnings?: string[];
    /** Banda de cordura del backend: la cifra cae fuera de 0,2x-5x el precio.
     *  Antes se descartaba en el mapeo y Cartera/Inicio pintaban el valor
     *  extremo (BN, BABA, ASTS) como una cifra más, sin el aviso que la
     *  ficha sí servía (A22). */
    plausibilityWarning?: FairValuePlausibilityWarning;
    value: number;
    source: FairValueSource;
    label: string;
    asOf: string | null;
    currency: string | null;
    publishable: boolean;
    stale?: boolean;
};

export type HoldingDcaLevel = {
    level: number;
    label: string;
    forming: boolean;
    signalDate: string | null;
    color: string | null;
    fg: string | null;
    /** El cierre usado supera la edad máxima del motor: el nivel no es actual. */
    stale?: boolean;
    /** Días desde el último cierre usado; null si el motor no lo declara. */
    dataAgeDays?: number | null;
};

/** Por qué una posición no tiene nivel DCA, tal y como lo declara el motor
 *  (`evaluation_status`/`evaluation_reason` de /api/watchlist/dca-signals).
 *  Antes el mapeo lo descartaba y Cartera/Inicio pintaban «Sin nivel» para
 *  todo: sin evaluar, omitido por historia insuficiente y evaluación fallida
 *  se leían igual, y el motivo que la Watchlist sí enseña se perdía.
 *  `not_tracked` lo añade la action: el símbolo ni figura en la lista que
 *  evalúa el motor. */
export type HoldingDcaAbsenceStatus =
    | 'never_run' | 'job_failed' | 'skipped' | 'running' | 'pending' | 'unknown' | 'not_tracked';

export type HoldingDcaAbsence = {
    status: HoldingDcaAbsenceStatus;
    /** Motivo del motor en crudo (código tipo `sin_datos` o texto); null si no lo da. */
    reason: string | null;
};

/** Ausencia declarada de valor justo: el backend responde value=null con
 *  su motivo (sin tesis, inputs que faltan, cuarentena de extremo...).
 *  Antes el mapeo la descartaba y la tarjeta solo pintaba «—»: el hueco
 *  se leía como tarjeta vacía y el motivo solo vivía en un title. */
export type HoldingFairValueAbsence = {
    label: string;
    reason: string | null;
    missingInputs: string[];
    asOf: string | null;
    quarantined: boolean;
};

export type HoldingSignals = {
    fairValues: Record<string, HoldingFairValue>;
    /** Ausencias con motivo por ticker (opcional: lecturas viejas sin él). */
    fairValueAbsences?: Record<string, HoldingFairValueAbsence>;
    /** Ausencias DCA con motivo por ticker (opcional: lecturas viejas sin él). */
    dcaAbsences?: Record<string, HoldingDcaAbsence>;
    /** null = motor DCA no disponible (endpoint ausente o caído): «sin nivel». */
    dca: Record<string, HoldingDcaLevel> | null;
};

/** Señales con el fallo de CADA mitad por separado: un 503 del motor de
 *  valores justos no convierte el nivel DCA en «sin nivel», ni una caída
 *  del DCA en «sin valor justo». */
export type HoldingSignalsWithFailures = HoldingSignals & {
    fairValuesFailed: boolean;
    dcaFailed: boolean;
};

export const NO_DCA_LEVEL = 'Sin nivel';

const SOURCES: readonly FairValueSource[] = ['tesis', 'motor', 'motor_orientativo'];

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** Respuesta de /api/valuation/fair-value → mapa por ticker (solo lecturas válidas). */
export function mapFairValues(raw: unknown): Record<string, HoldingFairValue> {
    const out: Record<string, HoldingFairValue> = {};
    const items = isRecord(raw) && isRecord(raw.items) ? raw.items : {};
    for (const [ticker, item] of Object.entries(items)) {
        if (!isRecord(item)) continue;
        const value = typeof item.value === 'number' ? item.value : null;
        const source = SOURCES.find((s) => s === item.source);
        if (value === null || !(value > 0) || !Number.isFinite(value) || !source) continue;
        const warnings = fairValueWarnings(item.warnings);
        const plausibilityWarning = mapPlausibilityWarning(item.plausibility_warning);
        out[ticker.toUpperCase()] = {
            value,
            source,
            label: typeof item.label === 'string' && item.label ? item.label : 'Valor justo',
            asOf: typeof item.as_of === 'string' ? item.as_of : null,
            currency: typeof item.currency === 'string' ? item.currency : null,
            // Fuente orientativa con publishable=true es la contradicción que
            // dejaba la fila como firme y la cobertura en 0 de N: manda la
            // fuente, nunca se presenta un orientativo como publicable.
            publishable: item.publishable === true && source !== 'motor_orientativo',
            ...(item.stale === true ? { stale: true } : {}),
            ...(warnings.length ? { warnings } : {}),
            ...(plausibilityWarning ? { plausibilityWarning } : {}),
        };
    }
    return out;
}

/** Respuesta de /api/valuation/fair-value → ausencias con motivo por ticker.
 *  Solo lecturas sin cifra válida: una cifra presente nunca es ausencia, y
 *  sin motivo ni etiqueta no se inventa texto (queda fuera del mapa). */
export function mapFairValueAbsences(raw: unknown): Record<string, HoldingFairValueAbsence> {
    const out: Record<string, HoldingFairValueAbsence> = {};
    const items = isRecord(raw) && isRecord(raw.items) ? raw.items : {};
    for (const [ticker, item] of Object.entries(items)) {
        if (!isRecord(item)) continue;
        const value = typeof item.value === 'number' ? item.value : null;
        if (value !== null && value > 0 && Number.isFinite(value)) continue;
        const reason = typeof item.reason === 'string' && item.reason.trim() ? item.reason.trim() : null;
        const label = typeof item.label === 'string' && item.label.trim() ? item.label.trim() : null;
        if (!reason && !label) continue;
        out[ticker.toUpperCase()] = {
            label: label ?? 'Sin valor justo',
            reason,
            missingInputs: Array.isArray(item.missing_inputs)
                ? item.missing_inputs.filter((x): x is string => typeof x === 'string' && x.trim().length > 0)
                : [],
            asOf: typeof item.as_of === 'string' ? item.as_of : null,
            quarantined: item.quarantined === true,
        };
    }
    return out;
}

/** Aviso de banda saneado: sin mensaje no hay aviso (nunca inventado);
 *  ratio/banda solo si son números finitos y la banda es un par ordenado. */
function mapPlausibilityWarning(raw: unknown): FairValuePlausibilityWarning | null {
    if (!isRecord(raw)) return null;
    const message = typeof raw.message_es === 'string' ? raw.message_es.trim()
        : typeof raw.message === 'string' ? raw.message.trim() : '';
    if (!message) return null;
    const ratio = typeof raw.ratio_to_price === 'number' && Number.isFinite(raw.ratio_to_price) && raw.ratio_to_price > 0
        ? raw.ratio_to_price : null;
    const bandRaw = Array.isArray(raw.band) && raw.band.length === 2 ? raw.band : null;
    const band: [number, number] | null = bandRaw
        && typeof bandRaw[0] === 'number' && typeof bandRaw[1] === 'number'
        && Number.isFinite(bandRaw[0]) && Number.isFinite(bandRaw[1])
        && bandRaw[0] > 0 && bandRaw[1] > bandRaw[0]
        ? [bandRaw[0], bandRaw[1]] : null;
    return { message, ratioToPrice: ratio, band };
}

/** Respuesta de /api/watchlist/dca-signals → mapa por ticker; null si no es válida. */
export function mapDcaSignals(raw: unknown): Record<string, HoldingDcaLevel> | null {
    if (!isRecord(raw) || !Array.isArray(raw.items)) return null;
    const out: Record<string, HoldingDcaLevel> = {};
    for (const item of raw.items) {
        if (!isRecord(item) || typeof item.symbol !== 'string' || !isRecord(item.state)) continue;
        const state = item.state;
        if (typeof state.level !== 'number' || typeof state.label !== 'string') continue;
        out[item.symbol.toUpperCase()] = {
            level: state.level,
            label: state.label,
            forming: state.status === 'forming',
            signalDate: typeof state.signal_date === 'string' ? state.signal_date : null,
            color: typeof state.color === 'string' ? state.color : null,
            fg: typeof state.fg === 'string' ? state.fg : null,
            ...(state.stale === true ? { stale: true } : {}),
            dataAgeDays: typeof state.data_age_days === 'number' && Number.isFinite(state.data_age_days)
                ? state.data_age_days : null,
        };
    }
    return out;
}

const DCA_ABSENCE_STATUSES: readonly HoldingDcaAbsenceStatus[] =
    ['never_run', 'job_failed', 'skipped', 'running', 'pending', 'unknown'];

/**
 * Respuesta de /api/watchlist/dca-signals → ausencias con motivo por ticker:
 * solo filas SIN nivel válido (una fila con nivel nunca es ausencia). El
 * estado desconocido o ausente degrada a `never_run` si el motor no declara
 * ninguno (backends antiguos) y a `unknown` si declara uno no reconocido o
 * un `evaluated` sin nivel utilizable: nunca se inventa un motivo.
 */
export function mapDcaAbsences(raw: unknown): Record<string, HoldingDcaAbsence> {
    const out: Record<string, HoldingDcaAbsence> = {};
    if (!isRecord(raw) || !Array.isArray(raw.items)) return out;
    for (const item of raw.items) {
        if (!isRecord(item) || typeof item.symbol !== 'string') continue;
        const state = isRecord(item.state) ? item.state : null;
        if (state && typeof state.level === 'number' && typeof state.label === 'string') continue;
        const declared = typeof item.evaluation_status === 'string' ? item.evaluation_status : null;
        const status = DCA_ABSENCE_STATUSES.find((s) => s === declared)
            ?? (declared === null ? 'never_run' : 'unknown');
        out[item.symbol.toUpperCase()] = {
            status,
            reason: typeof item.evaluation_reason === 'string' && item.evaluation_reason.trim()
                ? item.evaluation_reason.trim() : null,
        };
    }
    return out;
}

/** Nivel sin traducir que manda el motor (dca_signal_engine) → inglés. */
const DCA_LABELS_EN: Record<string, string> = { 'RECORTE LIGERO': 'LIGHT TRIM', 'RECORTE FUERTE': 'STRONG TRIM' };

/** Texto del nivel DCA para una posición: «4X DCA», «2X DCA (provisional)» o «Sin nivel».
 *  Con `locale` «en», «No level» y los recortes en inglés; el español no cambia. */
export function dcaLevelText(level: HoldingDcaLevel | null | undefined, locale: string = 'es'): string {
    const en = locale === 'en';
    if (!level) return en ? 'No level' : NO_DCA_LEVEL;
    const label = en ? (DCA_LABELS_EN[level.label] ?? level.label) : level.label;
    return level.forming ? `${label} (provisional)` : label;
}

/** Fuente del valor justo tal y como la rotula el motor (fair_value_service), en inglés:
 *  «Tesis publicada v3 (antigua)» → «Published thesis v3 (old)». En español, tal cual. */
export function fairValueLabelText(label: string, locale: string = 'es'): string {
    if (locale !== 'en') return label;
    // El sufijo de banda lo añade el backend a cualquier fuente (tesis o
    // motor): se separa, se traduce el resto y se repone traducido.
    const bandSuffix = ' · fuera de banda de plausibilidad';
    if (label.endsWith(bandSuffix)) {
        return `${fairValueLabelText(label.slice(0, -bandSuffix.length), locale)} · outside plausibility band`;
    }
    // La etiqueta canónica dice qué cifra es el valor (« · valor esperado»
    // o « · escenario base») salga de la tesis o del motor: cartera pinta
    // la misma que la ficha y el memo, también en inglés.
    const thesis = /^Tesis publicada v(\d+)( \(antigua\))?( · (?:valor esperado|escenario base))?/.exec(label);
    if (thesis) {
        const tail = label.slice(thesis[0].length)
            .replaceAll(' · con inputs estimados', ' · with estimated inputs')
            .replaceAll(' · con avisos del modelo', ' · with model warnings')
            .replaceAll(' · fuera de banda de plausibilidad', ' · outside plausibility band');
        const figure = thesis[3] === ' · valor esperado' ? ' · expected value'
            : thesis[3] === ' · escenario base' ? ' · base scenario' : '';
        return `Published thesis v${thesis[1]}${thesis[2] ? ' (old)' : ''}${figure}${tail}`;
    }
    // El motor rotula «Motor de valoración[( (orientativo))][ · valor esperado|escenario base]» y puede
    // encadenar sufijos fijos (« · con inputs estimados», « · con avisos del modelo») o el
    // método (texto libre). Se traducen la base y los sufijos fijos; el método pasa tal cual.
    const engine = /^Motor de valoración( \(orientativo\))?( · (?:valor esperado|escenario base))?/.exec(label);
    if (engine) {
        const tail = label
            .slice(engine[0].length)
            .replace(/ · sin tesis publicada \(v(\d+) sin publicar\)/, ' · no published thesis (v$1 unpublished)')
            .replaceAll(' · con inputs estimados', ' · with estimated inputs')
            .replaceAll(' · con avisos del modelo', ' · with model warnings')
            .replaceAll(' · fuera de banda de plausibilidad', ' · outside plausibility band');
        const figure = engine[2] === ' · valor esperado' ? ' · expected value'
            : engine[2] === ' · escenario base' ? ' · base scenario' : '';
        return `Valuation engine${engine[1] ? ' (indicative)' : ''}${figure}${tail}`;
    }
    const known: Record<string, string> = {
        'Valor justo': 'Fair value',
        'Sin valor justo': 'No fair value',
    };
    return known[label] ?? label;
}

/** ÚNICA regla de «valor justo publicable vigente» para cartera e inicio:
 *  publicable declarado, fuente no orientativa, sin aviso de banda y no
 *  antiguo. Antes cada superficie combinaba las banderas a su manera: la
 *  cobertura excluía el publicable con aviso de banda (0 de 7) mientras su
 *  fila lo pintaba sin insignia orientativa, como una cifra firme más. */
export function isPublishableFairValue(
    fair: HoldingFairValue | null | undefined,
): fair is HoldingFairValue {
    return fair != null && fair.publishable === true
        && fair.source !== 'motor_orientativo'
        && !fair.plausibilityWarning && !fair.stale
        && Number.isFinite(fair.value) && fair.value > 0;
}

/** Distancia del precio al valor justo en % (positivo = margen al alza).
 *  Solo si ambas cifras están en la MISMA divisa; si no, null (no se mezclan
 *  divisas ni peniques/libras).
 *
 *  Solo con valor justo PUBLICABLE (misma regla que safetyMargin y
 *  CanonicalFairValueInline): el orientativo del motor se enseña como cifra
 *  etiquetada, pero su potencial derivado no es señal decisoria. Sin este
 *  gate, Inicio pintaba «VJ +X % · orient.» y Oportunidades rankeaba por un
 *  potencial que la ficha y la Watchlist ya retenían. */
export function fairValueGapPercent(
    price: number | null | undefined,
    priceCurrency: string | null | undefined,
    fair: HoldingFairValue | null | undefined,
): number | null {
    // Fuera de banda según el backend: la cifra se enseña etiquetada, pero
    // su potencial no es señal aunque el precio de esta pantalla (otra
    // fecha/divisa) caiga ya dentro de 0,2x-5x.
    // Misma puerta que la cobertura y la insignia de la fila
    // (isPublishableFairValue): orientativo, antiguo o fuera de banda se
    // enseña etiquetado, pero su potencial no es señal vigente.
    if (!isPublishableFairValue(fair) || price == null || !(price > 0) || !Number.isFinite(price)) return null;
    // Unidad, no solo divisa: «GBp» (peniques) no es «GBP». Pasar a mayúsculas
    // igualaba 1.200 p con un valor justo de 15 £. El precio va a la unidad
    // mayor; un valor justo rotulado en una subunidad no se compara.
    const quoteUnit = chartPriceUnit(priceCurrency);
    const fairUnit = chartPriceUnit(fair.currency);
    if (!quoteUnit || !fairUnit || fairUnit.divisor !== 1 || quoteUnit.currency !== fairUnit.currency) return null;
    const major = price / quoteUnit.divisor;
    // Banda de plausibilidad 0,2x-5x (la misma del motor y las tarjetas):
    // fuera, el potencial no es señal (PRM +2.606 % a 27x encabezaba
    // Inicio/cartera; AMD -89 % a 0,11x). No se recorta: no se publica.
    const ratio = fair.value / major;
    if (ratio < 0.2 * (1 - 1e-9) || ratio > 5 * (1 + 1e-9)) return null;
    return ((fair.value - major) / major) * 100;
}


/** Por qué una fila con valor justo no lleva margen frente al precio. */
export type FairValueGapAbsenceReason =
    | 'indicative' | 'stale' | 'out-of-band' | 'currency' | 'no-price';

/**
 * Motivo de la ausencia de margen, con las MISMAS puertas que
 * fairValueGapPercent y en su orden: null si el margen sí se publica o si
 * no hay valor justo (eso ya lo dice la fila). Antes unas filas llevaban
 * «(+X % vs precio)» y otras solo la cifra, sin decir si faltaba por
 * orientativo, tesis antigua, divisa distinta o banda: el hueco se leía
 * como un olvido y el margen, como incoherente entre filas.
 */
export function fairValueGapAbsenceReason(
    price: number | null | undefined,
    priceCurrency: string | null | undefined,
    fair: HoldingFairValue | null | undefined,
): FairValueGapAbsenceReason | null {
    if (!fair || !Number.isFinite(fair.value) || fair.value <= 0) return null;
    if (fair.plausibilityWarning) return 'out-of-band';
    if (!fair.publishable || fair.source === 'motor_orientativo') return 'indicative';
    if (fair.stale) return 'stale';
    if (price == null || !(price > 0) || !Number.isFinite(price)) return 'no-price';
    const quoteUnit = chartPriceUnit(priceCurrency);
    const fairUnit = chartPriceUnit(fair.currency);
    if (!quoteUnit || !fairUnit || fairUnit.divisor !== 1 || quoteUnit.currency !== fairUnit.currency) return 'currency';
    const ratio = fair.value / (price / quoteUnit.divisor);
    if (ratio < 0.2 * (1 - 1e-9) || ratio > 5 * (1 + 1e-9)) return 'out-of-band';
    return null;
}

/**
 * Cobertura de valor justo con denominador único y declarado: titular
 * con cifra enseñada (withValue) y subconjunto publicable vigente,
 * para que Cartera e Inicio cuenten lo mismo: símbolos únicos de posiciones
 * abiertas (cantidad distinta de cero —un corto también es posición— o sin
 * cantidad registrada), sin caja y sin contar dos veces las filas duplicadas
 * de una misma empresa en varias carteras.
 *
 * El numerador cuenta solo cifras publicables, vigentes y dentro de la
 * banda de plausibilidad: el texto dice «valor justo publicado en X de Y»
 * y antes un orientativo del motor, un extremo fuera de banda (27x el
 * precio) o una tesis antigua (stale, sin potencial según
 * fairValueGapPercent) sumaba como publicado, así que la fracción decía
 * 1 de 7 cuando esa única cifra no era señal vigente. Esos símbolos van
 * en `indicative` (cifra etiquetada, no señal) y también en `missing`
 * (sin valor publicable vigente), de modo que
 * withFairValue + missing.length === total siempre.
 */
export function fairValueCoverage(
    holdings: readonly { symbol: string; quantity?: number | null }[],
    fairValues: Record<string, HoldingFairValue> | null | undefined,
): { withFairValue: number; withValue: number; total: number; missing: string[]; indicative: string[] } {
    const symbols = [...new Set(
        holdings
            .filter((holding) => holding.quantity === undefined || holding.quantity === null
                || (Number.isFinite(holding.quantity) && holding.quantity !== 0))
            .map((holding) => holding.symbol.toUpperCase()),
    )].sort();
    const publishable = (symbol: string): boolean => isPublishableFairValue(fairValues?.[symbol]);
    const missing = symbols.filter((symbol) => !publishable(symbol));
    const indicative = symbols.filter((symbol) => fairValues?.[symbol] && !publishable(symbol));
    // withValue = posiciones con cifra canónica enseñada en su fila (la
    // misma que la ficha), publicable u orientativa etiquetada. El titular
    // cuenta eso: «0 de 7» con 5 orientativos visibles era falso frente a
    // la ficha que sí valora; lo publicable vigente va en withFairValue y
    // lo orientativo se declara aparte, nunca como señal.
    const withValue = symbols.filter((symbol) => fairValues?.[symbol]).length;
    return { withFairValue: symbols.length - missing.length, withValue, total: symbols.length, missing, indicative };
}
