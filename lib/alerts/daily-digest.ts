/**
 * Resumen diario (daily_digest): datos reales que el productor ya guarda en
 * metadata.digest_items y que el correo/Telegram ya consumen. La tarjeta en
 * la app los descartaba al mapear la alerta y pintaba una frase genérica;
 * este parser defensivo es el consumidor que faltaba. Sin digest_items
 * (alertas antiguas) devuelve null y la UI cae al texto honesto de siempre:
 * nunca se inventa una variación.
 */
export interface DailyDigestItem {
    ticker: string;
    /** Variación del cierre ajustado en puntos porcentuales (3.02 = +3,02 %); null = sin dato, nunca 0. */
    pct: number | null;
    /** Estado del productor: "disponible" | "sin datos" | "hueco de sesión" | otro texto suyo. */
    status: string | null;
}

/** Classify the producer's persisted status without treating a session gap as zero. */
export function isDailyDigestSessionGap(status: string | null): boolean {
    switch (status) {
        case 'hueco de sesión': return true;
        default: return false;
    }
}

export interface DailyDigestData {
    /** Fecha del cierre resumido (YYYY-MM-DD); null si el productor no la guardó. */
    asOf: string | null;
    /** Cobertura declarada por el productor ("completa" | "parcial" | ...); null si no consta. */
    coverage: string | null;
    items: DailyDigestItem[];
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
    typeof value === 'object' && value !== null && !Array.isArray(value);

function finitePct(value: unknown): number | null {
    if (typeof value === 'number') return Number.isFinite(value) ? value : null;
    if (typeof value === 'string' && value.trim() !== '') {
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : null;
    }
    return null;
}

export function parseDailyDigest(metadata: unknown): DailyDigestData | null {
    if (!isRecord(metadata) || !Array.isArray(metadata.digest_items)) return null;
    const items: DailyDigestItem[] = [];
    for (const row of metadata.digest_items) {
        if (!isRecord(row)) continue;
        items.push({
            ticker: typeof row.ticker === 'string' ? row.ticker.trim().toUpperCase() : '',
            pct: finitePct(row.pct ?? row.price_change_pct),
            status: typeof row.status === 'string' && row.status.trim() !== '' ? row.status.trim() : null,
        });
    }
    const asOfRaw = metadata.as_of ?? metadata.digest_date;
    const asOf = typeof asOfRaw === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(asOfRaw) ? asOfRaw : null;
    const coverage = typeof metadata.coverage === 'string' && metadata.coverage.trim() !== ''
        ? metadata.coverage.trim()
        : null;
    return { asOf, coverage, items };
}
