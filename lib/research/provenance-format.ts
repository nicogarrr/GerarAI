// @ts-expect-error TS5097: explicit extension for node strip-types guards.
import { formatCompact, formatMoney, formatMoneyCompact, formatNumber, naFor, visibleIntlSpaces } from '../format.ts';
// @ts-expect-error TS5097
import { RESEARCH_BPS_UNITS, RESEARCH_FRACTION_UNITS, RESEARCH_PERCENT_UNITS, researchMoneyUnit } from './monetary-unit.ts';
// @ts-expect-error TS5097: explicit extension for node strip-types guards.
import { createTranslator } from '../i18n/translate.ts';

/**
 * Fichas «etiqueta / valor» para los inputs inferidos de una tesis (F4).
 * Antes salian claves crudas (addressable_subscribers) y decimales largos
 * (0.1442999). Aqui: etiqueta en español y valor formateado, con un unico
 * criterio: dinero en dolares estilo ingles ($4.87B), porcentajes con coma
 * (14,4 %), cantidades con separador de miles.
 */

const NA = "N/D";

const UNIT_NAMES: Record<string, string> = { shares: "acciones", share: "acción", x: "x" };
// Códigos internos de unidad (vocabulario de almacenamiento/proveedor) que
// nunca se pintan tal cual: o se traducen a su forma legible o se omiten.
const INTERNAL_UNITS = new Set(["unknown", "index", "level", "fx", "score", "multiple", "multiples"]);
const SCALE_WORDS: Record<string, { es: string; en: string }> = {
    thousands: { es: "miles", en: "k" },
    millions: { es: "M", en: "M" },
    billions: { es: "mil M", en: "B" },
};
const CURRENCY_SYMBOLS: Record<string, string> = { USD: "US$", EUR: "€", GBP: "£", JPY: "¥", CHF: "CHF" };

function isInternalUnitToken(rawUnit: string, lower: string): boolean {
    return INTERNAL_UNITS.has(lower)
        || /^[A-Za-z0-9]+(_[A-Za-z0-9]+)+$/.test(rawUnit)
        || /^[A-Z]{2,}[0-9]*$/.test(rawUnit)
        || /^[a-z]+([A-Z][a-z]+)+$/.test(rawUnit);
}

function toNumber(value: number | string | null | undefined): number | null {
    if (value === null || value === undefined || value === "") return null;
    if (typeof value === "string" && value.trim() === "") return null;
    const parsed = typeof value === "number" ? value : Number(String(value).replace(/,/g, ""));
    return Number.isFinite(parsed) ? parsed : null;
}

/**
 * Dinero en la divisa DECLARADA, en es-ES para todas las divisas
 * («4,87 mil M US$», «14,40 €»; Nico 29-oct-2026, antes USD en inglés).
 */
export function formatMoneyShort(value: number, currency: string): string {
    const abs = Math.abs(value);
    // Escala compacta SIEMPRE con 2 decimales (4,87 mil M, no 4,9 mil M).
    // USD como la capitalización (4,87 mil M US$; 148,4 mil M US$).
    if (abs >= 1e6) return formatMoneyCompact(value, currency, currency === "USD" ? {} : { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    // formatMoney: espacio normal antes de la divisa (no «44,85GBP»).
    const digits = abs >= 100 ? 0 : 2;
    return formatMoney(value, currency, { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

function plainNumber(parsed: number): string {
    // Escala compacta y miles del formateador compartido: Intl suelto dejaba
    // 4 cifras sin separador («1234» junto a «12.345») y «9447 M».
    return Math.abs(parsed) >= 1e6
        ? formatCompact(parsed, { maximumFractionDigits: 2 })
        : formatNumber(parsed, { maximumFractionDigits: 2 });
}

/** Unidades con escala («$m», «millionsOfShares»): se conserva
 *  la cifra declarada y la escala se escribe legible, nunca el código crudo. */
function scaledUnitText(parsed: number, rawUnit: string, locale: "es" | "en"): string | null {
    const number = locale === "en"
        ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(parsed)
        : formatNumber(parsed, { maximumFractionDigits: 2 }, undefined, locale);
    const symbolScale = /^([$€£¥])(k|m|bn|b)$/i.exec(rawUnit);
    const shareScale = /^(thousands|millions|billions)(?:OfShares|_shares|_acciones)$/i.exec(rawUnit)
        ?? /^(?:shares|acciones)_(thousands|millions|billions)$/i.exec(rawUnit);
    if (shareScale) {
        const scale = SCALE_WORDS[shareScale[1].toLowerCase()][locale];
        return locale === "en" ? `${number} ${scale} shares` : `${number} ${scale} acciones`;
    }
    let currency: string | null = null;
    let scale: string | null = null;
    if (symbolScale) {
        currency = ({ $: "USD", "€": "EUR", "£": "GBP", "¥": "JPY" } as Record<string, string>)[symbolScale[1]] ?? null;
        scale = SCALE_WORDS[({ k: "thousands", m: "millions", bn: "billions", b: "billions" } as Record<string, string>)[symbolScale[2].toLowerCase()] ?? "millions"][locale];
    }
    if (!currency || !scale) return null;
    const label = locale === "en" ? currency : CURRENCY_SYMBOLS[currency] ?? currency;
    return `${number} ${scale} ${label}`;
}

/** Do not use the scale, suffix or display symbol of an unverified token. */
function declaredMoneyText(parsed: number, rawUnit: string, locale: "es" | "en"): string | null {
    const unit = researchMoneyUnit(rawUnit);
    if (!unit) return null;
    const unscaled = () => formatNumber(parsed, { maximumFractionDigits: 12 }, undefined, locale);
    if (unit.kind === "unverified") return unscaled();
    const plain = locale === "es" ? plainNumber(parsed) : enPlainNumber(parsed);
    const label = locale === "es" && unit.kind === "major" ? CURRENCY_SYMBOLS[unit.code] ?? unit.code : unit.label ?? unit.code;
    if (unit.form === "thousands" || unit.form === "millions" || unit.form === "billions") {
        const number = formatNumber(parsed, { maximumFractionDigits: 2 }, undefined, locale);
        return `${number} ${SCALE_WORDS[unit.form][locale]} ${label}`;
    }
    if (unit.form === "unit") return createTranslator(locale)('research.metricPerUnit', { amount: `${plain} ${unit.label ?? unit.code}` });
    if (unit.kind === "subunit") {
        // No conversion to the principal unit; use the known display literal.
        const amount = unit.label === "p"
            ? formatMoney(parsed, "GBp", { minimumFractionDigits: 2, maximumFractionDigits: 2 }, undefined, locale)
            : `${plain} ${unit.label}`;
        return unit.form === "share" ? createTranslator(locale)('research.metricPerShare', { amount }) : amount;
    }
    if (unit.form === "share") return createTranslator(locale)('research.metricPerShare', {
        amount: locale === "es" ? formatMoneyShort(parsed, unit.code) : `${plain} ${unit.code}`,
    });
    if (locale === "es") return formatMoneyShort(parsed, unit.code);
    const abs = Math.abs(parsed);
    return new Intl.NumberFormat("en-US", abs >= 1e6
        ? { style: "currency", currency: unit.code, notation: "compact", minimumFractionDigits: 2, maximumFractionDigits: 2 }
        : { style: "currency", currency: unit.code, maximumFractionDigits: abs >= 100 ? 0 : 2, minimumFractionDigits: abs >= 100 ? 0 : 2 }).format(parsed);
}

function enPlainNumber(value: number): string {
    return new Intl.NumberFormat("en-US", Math.abs(value) >= 1e6
        ? { notation: "compact", minimumFractionDigits: 2, maximumFractionDigits: 2 }
        : { maximumFractionDigits: 2 }).format(value);
}

/**
 * Valor legible de un input de la tesis. SOLO usa la unidad que declara el
 * dato: nunca adivina por el nombre de la clave ni por la magnitud. Sin unidad
 * declarada el numero va tal cual, sin simbolo ni %.
 *  - unidad "decimal"/"ratio": fraccion -> porcentaje (0,144 -> 14,4 %)
 *  - unidad "%": ya viene en porcentaje (25 -> 25,0 %)
 *  - codigo ISO (USD, EUR): importe en esa divisa
 *  - otra unidad: numero + unidad
 */
export function formatProvenanceValue(
    value: number | string | null | undefined,
    unit?: string | null,
    locale: "es" | "en" = "es",
): string {
    const parsed = toNumber(value);
    if (parsed === null) {
        if (typeof value === "string" && value.trim() !== "") return value.trim();
        return locale === "en" ? naFor("en") : NA;
    }
    const rawUnit = (unit ?? "").trim();
    const lower = rawUnit.toLowerCase();
    if (locale === "en") return formatProvenanceValueEn(parsed, rawUnit, lower);
    if (RESEARCH_FRACTION_UNITS.has(lower) || RESEARCH_PERCENT_UNITS.has(lower)) {
        const ratio = RESEARCH_PERCENT_UNITS.has(lower) ? parsed / 100 : parsed;
        return visibleIntlSpaces(new Intl.NumberFormat("es-ES", {
            style: "percent",
            useGrouping: "always",
            minimumFractionDigits: 1,
            maximumFractionDigits: 1,
        }).format(ratio));
    }
    if (['pure', 'unitless', 'dimensionless', 'count', 'number', 'units', 'unit', 'x'].includes(lower)) {
        return lower === 'x' ? `${plainNumber(parsed)} x` : plainNumber(parsed);
    }
    if (RESEARCH_BPS_UNITS.has(lower)) return `${plainNumber(parsed)} pb`;
    const money = declaredMoneyText(parsed, rawUnit, 'es');
    if (money !== null) return money;
    const scaled = scaledUnitText(parsed, rawUnit, 'es');
    if (scaled) return scaled;
    if (isInternalUnitToken(rawUnit, lower)) return plainNumber(parsed);
    if (rawUnit) return `${plainNumber(parsed)} ${UNIT_NAMES[lower] ?? rawUnit}`;
    return plainNumber(parsed);
}

/**
 * Versión en inglés (Ajustes → Idioma): mismas unidades y escala, con
 * separadores y nombres en inglés («$70.92M», «14.4%», «1,234 shares»).
 */
function formatProvenanceValueEn(parsed: number, rawUnit: string, lower: string): string {
    if (RESEARCH_FRACTION_UNITS.has(lower) || RESEARCH_PERCENT_UNITS.has(lower)) {
        const ratio = RESEARCH_PERCENT_UNITS.has(lower) ? parsed / 100 : parsed;
        return new Intl.NumberFormat("en-US", { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(ratio);
    }
    const plain = enPlainNumber(parsed);
    if (['pure', 'unitless', 'dimensionless', 'count', 'number', 'units', 'unit', 'x'].includes(lower)) {
        return lower === 'x' ? `${plain} x` : plain;
    }
    if (RESEARCH_BPS_UNITS.has(lower)) return `${plain} bps`;
    const money = declaredMoneyText(parsed, rawUnit, 'en');
    if (money !== null) return money;
    const scaled = scaledUnitText(parsed, rawUnit, 'en');
    if (scaled) return scaled;
    if (isInternalUnitToken(rawUnit, lower)) return plain;
    if (rawUnit) return `${plain} ${rawUnit}`;
    return plain;
}

/** "addressable_subscribers" -> "Suscriptores direccionables" (primera letra en mayuscula). */
export function capitalizeLabel(label: string): string {
    const clean = label.trim();
    return clean ? clean.charAt(0).toUpperCase() + clean.slice(1) : clean;
}
