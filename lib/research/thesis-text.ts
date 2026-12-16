// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types (guards).
import { frameworkTerm } from './framework-terms.ts';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types (guards).
import { metricLabel } from './metric-labels.ts';
// @ts-expect-error explicit extension for node guards.
import { thesisCodeLabel } from './thesis-code-label.ts';
// @ts-expect-error Explicit extension for node guards.
import { createTranslator, translateMessage } from '../i18n/translate.ts';
import type { Locale } from '../i18n/locale.ts';

const es = new Intl.NumberFormat('es-ES', { maximumFractionDigits: 0 });
const esSmall = new Intl.NumberFormat('es-ES', { maximumSignificantDigits: 3 });
const esMid = new Intl.NumberFormat('es-ES', { maximumFractionDigits: 2 });

/** Decimal largo del backend (-0.006019747112082423, 70918000.000000) -> es-ES legible. */
function shortNumber(raw: string): string {
    const value = Number(raw);
    if (!Number.isFinite(value)) return raw;
    const abs = Math.abs(value);
    if (abs >= 1000) return es.format(value);
    if (abs < 1) return esSmall.format(value);
    return esMid.format(value);
}

/**
 * Limpia prosa de tesis que el backend persiste con restos técnicos: claves
 * snake_case, decimales de 4+ cifras y puntuación doble ("..", "?."). Solo se
 * toca la presentación; el texto guardado no cambia.
 */
// Siglas y claves cortas de una sola palabra que el backend antiguo persistió
// en crudo dentro de prosa española («faltan valor contable, roe, aum, nav»,
// medido en prod 19 oct 2026 en resúmenes de CB/BN): la regla snake_case no
// las toca porque no llevan guion bajo. Lista cerrada de siglas financieras
// (ninguna es palabra de prosa española); lo demás sigue intacto. La guarda
// de contexto replica la regla snake_case (sin letra/dígito/_/./@/- pegados) y
// además excluye '?' y '=' alrededor: los tokens dentro de URLs y query
// strings (https://x.com/nav/roe?eps=1) no se tocan.
const SHORT_KEY = /(?<![\w/.@?=-])(?:roe|roa|roic|eps|ebitda|wacc|aum|nav|arr|arpu|noi|tpv|rpo|sbc)(?![\w/?=-])/g;

function missingTokens(text: string, locale: Locale = 'es'): string {
    if (!text.includes('None')) return text;
    const na = translateMessage(locale, 'common.na');
    // Source quotations are evidence, never Python-style missing values.
    return text.split(/("[^"\n]*"|'[^'\n]*'|«[^»\n]*»|“[^”\n]*”)/g).map((part, index) => {
        if (index % 2) return part;
        return part
            .replace(/`None`/g, '`' + na + '`')
            .replace(/([:=]\s*)None(?=\s*(?:$|[)\]},;.]|\n))/gm, '$1' + na)
            .replace(/^(\s*[([]?\s*)None(\s*[)\]]?\s*)$/gm, '$1' + na + '$2')
            .replace(/^None(?=\s*[:=])/gm, na);
    }).join('');
}

function sourceParts(text: string): string[] {
    return text.split(/(```[\s\S]*?```|https?:\/\/[^\s<>]+)/g);
}

/**
 * Texto guardado con UTF-8 leído como Latin-1 («PrÃ³ximos resultados»).
 * Defensa solo de pintado: si la cadena tiene el patrón típico (Ã o Â seguidos
 * de un byte de continuación) se intenta deshacer; si no decodifica como UTF-8
 * válido, o algún carácter queda fuera de Latin-1, se devuelve tal cual. El
 * dato corrupto sigue en la base y hay que limpiarlo en origen.
 */
export function repairMojibake(text: string): string {
    if (!/[\u00C2\u00C3][\u0080-\u00BF]/.test(text)) return text;
    const bytes = new Uint8Array(text.length);
    for (let i = 0; i < text.length; i += 1) {
        const code = text.charCodeAt(i);
        if (code > 0xff) return text;
        bytes[i] = code;
    }
    try {
        return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    } catch {
        return text;
    }
}

export function cleanThesisText(text: string | null | undefined): string {
    if (!text) return text ?? '';
    return sourceParts(text).map(part => {
        if (part.startsWith('http') || part.startsWith('```')) return part;
        return missingTokens(repairMojibake(part))
        .replace(/\b(?:unassigned|preview_only|fact_anchored_sensitivity|not_publishable|valuation_not_publishable|thesis_not_publishable|model_not_publishable|thesis_not_published|no_thesis|no_fair_value|stale_fair_value|fair_value_not_plausible|not_plausible|model_discrepancy|wide_scenario_range|model_warnings|estimated_inputs|currency_mismatch|upside_out_of_band)\b/g, (code) => thesisCodeLabel(code))
        .replace(/(?<![\w/.@-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/-])/g, (token) => {
            const known = frameworkTerm(token) ?? metricLabel(token);
            return known.replaceAll('_', ' ');
        })
        .replace(SHORT_KEY, (token) => frameworkTerm(token) ?? metricLabel(token))
        .replace(/(?<![\w.])-?\d+\.\d{4,}(?![\d.]*\d\.)/g, (num) => shortNumber(num))
        .replace(/([?!])\.(?!\.)/g, '$1')
        .replace(/(?<!\.)\.{2}(?!\.)/g, '.');
    }).join('');
}

const isoDate = new Intl.DateTimeFormat('es-ES', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Europe/Madrid' });
const isoCalendarDate = new Intl.DateTimeFormat('es-ES', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const ISO_TIMESTAMP = /(?<![\d-])\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?(?![\d:])/g;
// Decimal con punto pegado a % ("36.2%") -> "36,2 %" como el resto de la ficha.
const DOT_PERCENT = /(?<![\w.])(-?\d{1,3}\.\d{1,2})\s?%/g;

/** Fechas ISO y porcentajes con punto -> es-ES. Solo presentacion; el resto intacto. */
export function localizeMemoNumbers(text: string): string {
    return text
        .replace(ISO_TIMESTAMP, (iso) => {
            const zoned = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso);
            const date = new Date(zoned ? iso : `${iso}Z`);
            return Number.isNaN(date.getTime()) ? iso : (zoned ? isoDate : isoCalendarDate).format(date);
        })
        .replace(DOT_PERCENT, (_m, num: string) => `${num.replace('.', ',')}\u00A0%`);
}

/** Present a legacy memo without translating quoted evidence, source URLs or code samples. */
export function cleanThesisMarkdown(text: string, locale: Locale = 'es'): string {
    const t = createTranslator(locale);
    const lines: string[] = [];
    let fence = '';
    let duplicate = false;
    for (const line of text.split('\n')) {
        const marker = /^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1];
        if (fence || marker) {
            if (!fence && marker) fence = marker;
            else if (marker?.startsWith(fence) && line.trim() === marker) fence = '';
            if (!duplicate) lines.push(line);
            continue;
        }
        // Never treat a heading in a code sample as part of the memo's structure.
        if (line.startsWith('## ')) duplicate = lines.length > 0 && line.trimEnd() === '## 24. Análisis narrativo INFERIDO';
        if (duplicate) continue;
        const parts = line.split(/(https?:\/\/[^\s<>]+|`[^`]*`|"[^"]*"|'[^']*'|«[^»]*»|“[^”]*”)/gi);
        lines.push(parts.map((part, index) => {
            if (index % 2) return part === '`None`' ? '`' + t('common.na') + '`' : part;
            const formatted = locale === 'es' ? localizeMemoNumbers(part) : part;
            return missingTokens(formatted, locale)
                .replace(/\b(?:insufficient_data|unassigned|preview_only|fact_anchored_sensitivity|fiscal_year|free_cash_flow_or_fcf_margin|normalized_fcf_margin|revenue_history_two_periods|traceable_wacc|draft_failed_audit|estimacion_llm|not_publishable|valuation_not_publishable|thesis_not_publishable|model_not_publishable|thesis_not_published|no_thesis|no_fair_value|stale_fair_value|fair_value_not_plausible|not_plausible|model_discrepancy|wide_scenario_range|model_warnings|estimated_inputs|currency_mismatch|upside_out_of_band|quema_de_caja)\b/g, (code) => thesisCodeLabel(code, locale))
                .replace(/Análisis narrativo INFERIDO/g, () => t('researchShared.memoText.narrative'))
                .replace(/median of latest annual FCF margins/g, () => t('researchShared.memoText.medianFcf'))
                .replace(/annual revenue CAGR across available history/g, () => t('researchShared.memoText.revenueCagr'))
                .replace(/diluted share count CAGR across available history/g, () => t('researchShared.memoText.sharesCagr'));
        }).join(''));
    }
    return lines.join('\n');
}
