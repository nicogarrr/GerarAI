/**
 * Procedencia visible de un precio: hora y fuente junto a la cifra.
 *
 * Idea portada de OpenStock, encendida por defecto (orden de Nicolás,
 * 2026-12-14); apagado de emergencia en el build con
 * NEXT_PUBLIC_PRICE_PROVENANCE_ENABLED=false (o 0/off). La fontanería de datos
 * (fuente y hora viajando con el precio) sí queda cableada para que, al
 * encenderlo, Inicio, Cartera, ficha y screener enseñen la misma cifra con
 * la misma hora y la misma fuente cuando leen el mismo cierre.
 *
 * Módulo puro: sin imports de servidor, probado con vitest.
 */

export type PriceProvenance = {
    /** Fuente declarada por el proveedor o registrada en BD (cruda o etiqueta). */
    source?: string | null;
    /** Fecha de sesión del cierre (YYYY-MM-DD) cuando no hay hora exacta. */
    date?: string | null;
    /** Instante de la cotización (epoch en segundos), si el proveedor lo da. */
    timestamp?: number | null;
    /** Instante de registro del cierre en BD (ISO), si consta. */
    registeredAt?: string | null;
};

/** Encendida por defecto; solo 'false'/'0'/'off' en el build la apagan. */
export function priceProvenanceEnabled(
    value: string | undefined = process.env.NEXT_PUBLIC_PRICE_PROVENANCE_ENABLED,
): boolean {
    const valor = (value ?? '').trim().toLowerCase();
    return valor !== 'false' && valor !== '0' && valor !== 'off';
}

const SOURCE_LABELS: Record<string, string> = {
    yfinance: 'Yahoo Finance',
    yahoo_finance: 'Yahoo Finance',
    yahoo_finance_intraday: 'Yahoo Finance',
    'yahoo finance': 'Yahoo Finance',
    finnhub: 'Finnhub',
    fmp: 'Financial Modeling Prep',
    sec: 'SEC EDGAR',
    edgar: 'SEC EDGAR',
};

/**
 * Etiqueta visible de una fuente. Un identificador interno desconocido
 * (snake_case, código) no se pinta en crudo: se declara como registrada.
 */
export function priceSourceLabel(raw: string | null | undefined): string | null {
    const value = raw?.trim();
    if (!value) return null;
    const known = SOURCE_LABELS[value.toLowerCase()];
    if (known) return known;
    // Paréntesis y comas: la fuente declarada los lleva («Alpaca IEX,
    // una bolsa (tu clave)», «Yahoo Finance (no oficial), retraso
    // posible»); sin ellos la procedencia pintaba solo la hora.
    return /^[A-Za-z][A-Za-z0-9 .&(),/-]*$/.test(value) && !value.includes('_') ? value : null;
}

function instantMs(provenance: PriceProvenance): number | null {
    if (typeof provenance.timestamp === 'number' && Number.isFinite(provenance.timestamp) && provenance.timestamp > 0) {
        return provenance.timestamp * 1000;
    }
    if (provenance.registeredAt) {
        const parsed = Date.parse(provenance.registeredAt);
        if (Number.isFinite(parsed)) return parsed;
    }
    return null;
}

/**
 * «12 dic 2026, 22:31 CET · Yahoo Finance» con hora exacta, o
 * «12 dic 2026 · Yahoo Finance» con solo fecha de sesión.
 * null cuando no hay ni fecha ni fuente que declarar (nunca se inventa).
 */
export function formatPriceProvenance(
    provenance: PriceProvenance,
    locale: 'es' | 'en' = 'es',
): string | null {
    const tag = locale === 'en' ? 'en-GB' : 'es-ES';
    const source = priceSourceLabel(provenance.source);
    const ms = instantMs(provenance);
    let when: string | null = null;
    if (ms !== null) {
        when = new Intl.DateTimeFormat(tag, {
            timeZone: 'Europe/Madrid',
            day: 'numeric', month: 'short', year: 'numeric',
            hour: '2-digit', minute: '2-digit', hourCycle: 'h23', hour12: false, timeZoneName: 'short',
        }).format(new Date(ms));
    } else if (provenance.date && /^\d{4}-\d{2}-\d{2}$/.test(provenance.date)) {
        // Día imposible (2026-02-31) no rueda a marzo: sin fecha válida
        // no se declara ninguna, en vez de pintar otra sesión.
        const literal = new Date(`${provenance.date}T12:00:00Z`);
        if (literal.toISOString().slice(0, 10) === provenance.date) {
            when = new Intl.DateTimeFormat(tag, {
                timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric',
            }).format(literal);
        }
    }
    const parts = [when, source].filter(Boolean);
    return parts.length ? parts.join(' · ') : null;
}
