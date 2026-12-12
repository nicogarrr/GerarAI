import type { TranslateFn } from '@/lib/i18n/translate';
import { normalizeImageQuantity } from '@/lib/portfolio/image-import';

/**
 * Contrato de la vista previa de importación por captura con LLM.
 * Ruta definitiva (alineada con el equipo backend):
 * `POST /api/portfolio/image/vision-preview`, JSON con `image_base64`,
 * sin `keep_image` (la imagen no se conserva). La respuesta se normaliza
 * aquí: se acepta la forma plana del contrato y la forma anidada de los
 * fixtures de diseño (`extraction` + `checks`), para no acoplar la UI a
 * cuál de las dos cierre el backend.
 *
 * Invariantes del diseño (diseno.md §0): los cotejos canónicos vienen del
 * backend y la UI los pinta, nunca los recalcula (Σ cantidad×precio medio
 * es el coste, no el valor); un cotejo bloqueante fallido impide confirmar
 * en cartera sin acuse que lo salte; la divisa del instrumento no se
 * precarga de la divisa base/total.
 */
export type CaptureConfidence = number | Record<string, number>;
export type CapturePosition = {
    ticker: string;
    market: string | null;
    /** Divisa del instrumento tal cual se ve; null = SIN_DATOS, no se precarga. */
    currency: string | null;
    quantity: string | null;
    price: string | null;
    priceCurrency: string | null;
    avgPrice: string | null;
    marketValue: string | null;
    marketValueCurrency: string | null;
    weightPctNetliq: string | null;
    pnlPct: string | null;
    rawText: string | null;
    confidence: CaptureConfidence | null;
};
export type CaptureCash = {
    currency: string;
    amount: string | null;
    /** false = cifra abreviada («-5.30K»): no es un saldo exacto importable. */
    exact: boolean;
    rawText: string | null;
};
export type CaptureTotals = {
    currency: string | null;
    positionsValue: string | null;
    cashTotal: string | null;
    cashTotalExact: boolean;
    totalValue: string | null;
};
export type CaptureCheck = {
    id: string;
    /** pass | pass_with_residual | warning | fail | insufficient_data */
    verdict: string;
    /** blocking | warning | info */
    severity: string;
    detail: string;
};
export type CapturePreview = {
    broker: string | null;
    /** true si el bróker se identificó por evidencia, no por marca visible. */
    brokerInferred: boolean;
    capturedAt: string | null;
    baseCurrency: string | null;
    imageHash: string | null;
    positions: CapturePosition[];
    cash: CaptureCash[];
    totals: CaptureTotals | null;
    checks: CaptureCheck[];
    warnings: string[];
};

export type CaptureErrorKind = 'no_byok' | 'unreadable' | 'rate_limit' | 'generic';
export type CaptureActionResult =
    | { ok: true; data: CapturePreview }
    | { ok: false; kind: CaptureErrorKind; error: string; retryAfterSeconds?: number | null };

type Raw = Record<string, unknown>;
const asRecord = (value: unknown): Raw => (value && typeof value === 'object' ? value as Raw : {});
const asText = (value: unknown): string | null =>
    value === null || value === undefined || value === '' ? null : String(value);
const asArray = (value: unknown): Raw[] => Array.isArray(value) ? value.map(asRecord) : [];

/** Normaliza la respuesta del backend (plana o con `extraction`) al modelo UI. */
export function normalizeCapturePreview(raw: unknown): CapturePreview {
    const root = asRecord(raw);
    const extraction = asRecord(root.extraction ?? root);
    const brokerRaw = extraction.broker;
    const broker = asRecord(brokerRaw);
    const captured = asRecord(extraction.captured);
    const baseCurrency = asRecord(extraction.base_currency);
    const totals = extraction.totals ? asRecord(extraction.totals) : null;
    return {
        broker: typeof brokerRaw === 'string' ? brokerRaw : asText(broker.label_raw ?? broker.id),
        brokerInferred: typeof brokerRaw === 'object' && brokerRaw !== null && !broker.label_raw,
        capturedAt: asText(extraction.captured_at ?? captured.datetime ?? captured.date ?? captured.time_raw),
        baseCurrency: asText(extraction.base_currency && typeof extraction.base_currency === 'string'
            ? extraction.base_currency : baseCurrency.value),
        imageHash: asText(root.image_hash ?? extraction.image_hash ?? root.extraction_hash),
        positions: asArray(extraction.positions).map(position => ({
            ticker: asText(position.ticker) ?? '',
            market: asText(position.market ?? position.exchange),
            currency: asText(position.currency),
            quantity: asText(position.quantity),
            price: asText(position.price),
            priceCurrency: asText(position.price_currency),
            avgPrice: asText(position.avg_price),
            marketValue: asText(position.market_value),
            marketValueCurrency: asText(position.market_value_currency),
            weightPctNetliq: asText(position.weight_pct_netliq),
            pnlPct: asText(position.pnl_pct),
            rawText: asText(position.raw_text),
            confidence: (position.confidence as CaptureConfidence | null) ?? null,
        })),
        cash: asArray(extraction.cash).map(row => ({
            currency: asText(row.currency) ?? '',
            amount: asText(row.amount),
            exact: row.exact !== false,
            rawText: asText(row.raw_text),
        })),
        totals: totals ? {
            currency: asText(totals.currency),
            positionsValue: asText(totals.positions_value),
            cashTotal: asText(totals.cash_total),
            cashTotalExact: totals.cash_total_exact !== false,
            totalValue: asText(totals.total_value),
        } : null,
        checks: asArray(root.checks ?? extraction.checks).map(check => ({
            id: asText(check.id) ?? '',
            verdict: (asText(check.verdict ?? check.status) ?? '').toLowerCase(),
            severity: (asText(check.severity) ?? 'warning').toLowerCase(),
            detail: asText(check.detail ?? check.explanation_es) ?? '',
        })),
        warnings: (Array.isArray(extraction.warnings ?? extraction.warnings_es)
            ? (extraction.warnings ?? extraction.warnings_es) as unknown[] : []).map(String),
    };
}

/** Borrador editable campo a campo; todo texto para no corregir en silencio. */
export type CaptureDraft = {
    ticker: string;
    market: string;
    currency: string;
    quantity: string;
    price: string;
    avgPrice: string;
    marketValue: string;
    weightPctNetliq: string;
    pnlPct: string;
    rawText: string | null;
    confidence: CaptureConfidence | null;
    include: boolean;
    /** true si el usuario tocó algún campo leído (queda marcado). */
    edited: boolean;
};
export type CaptureCashDraft = { currency: string; amount: string; exact: boolean; rawText: string | null; edited: boolean };

export function captureDrafts(preview: CapturePreview): CaptureDraft[] {
    return preview.positions.map(position => ({
        ticker: position.ticker,
        market: position.market ?? '',
        // Divisa del instrumento: solo la leída. Nunca la base ni la del total.
        currency: position.currency ?? '',
        quantity: position.quantity ?? '',
        price: position.price ?? '',
        avgPrice: position.avgPrice ?? '',
        marketValue: position.marketValue ?? '',
        weightPctNetliq: position.weightPctNetliq ?? '',
        pnlPct: position.pnlPct ?? '',
        rawText: position.rawText,
        confidence: position.confidence,
        include: true,
        edited: false,
    }));
}

export function captureCashDrafts(preview: CapturePreview): CaptureCashDraft[] {
    return preview.cash.map(row => ({
        currency: row.currency, amount: row.amount ?? '', exact: row.exact, rawText: row.rawText, edited: false,
    }));
}

/** Confianza de un campo (0–1) o null si el backend no la dio: no se inventa. */
export function fieldConfidence(confidence: CaptureConfidence | null, field: string): number | null {
    if (confidence === null || confidence === undefined) return null;
    const value = typeof confidence === 'number' ? confidence : confidence[field];
    return typeof value === 'number' && Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : null;
}

/** Cotejos bloqueantes fallidos: en cartera impiden confirmar, sin acuse. */
export function captureBlockingFailures(checks: CaptureCheck[]): CaptureCheck[] {
    return checks.filter(check => check.verdict === 'fail' && check.severity === 'blocking');
}

/** Cotejos con aviso (warning o residuo declarado): acuse visible, no bloquean. */
export function captureCheckWarnings(checks: CaptureCheck[]): CaptureCheck[] {
    return checks.filter(check =>
        check.verdict === 'warning' || check.verdict === 'pass_with_residual'
        || (check.verdict === 'fail' && check.severity !== 'blocking'));
}

/** Exposición bruta Σ%netliq de las filas incluidas, para declarar apalancamiento. */
export function captureGrossExposurePct(drafts: CaptureDraft[]): number | null {
    let total = 0;
    let seen = false;
    for (const draft of drafts) {
        if (!draft.include || !draft.weightPctNetliq.trim()) continue;
        const value = Number(draft.weightPctNetliq.replace(',', '.'));
        if (!Number.isFinite(value)) return null;
        total += Math.abs(value);
        seen = true;
    }
    return seen ? total : null;
}

/** Qué falta para poder confirmar, o null si está todo listo. */
export function capturePending(
    drafts: CaptureDraft[],
    destination: 'portfolio' | 'watchlist' | 'both',
    t: TranslateFn,
): string | null {
    const included = drafts.filter(draft => draft.include);
    if (included.length === 0) return t('portfolio.importCapture.pendingNoRows');
    const missing: string[] = [];
    const noTicker = included.filter(draft => !draft.ticker.trim()).length;
    const badQuantity = included.filter(draft => normalizeImageQuantity(draft.quantity) === null).length;
    const noCurrency = destination === 'watchlist'
        ? 0 : included.filter(draft => !/^[A-Za-z]{3}$/.test(draft.currency.trim())).length;
    if (noTicker) missing.push(t('portfolio.importCapture.pendingNoTicker', { n: noTicker }));
    if (badQuantity) missing.push(t('portfolio.importCapture.pendingBadQuantity', { n: badQuantity }));
    if (noCurrency) missing.push(t('portfolio.importCapture.pendingNoCurrency', { n: noCurrency }));
    return missing.length ? t('portfolio.importCapture.pendingMissing', { items: missing.join(', ') }) : null;
}
