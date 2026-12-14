/**
 * Etiqueta de fuente de una alerta disparada, derivada solo de datos que el
 * backend ya expone (sourceUrl, eventForm, eventDateSource): el dominio del
 * documento enlazado es la fuente que el usuario puede abrir y comprobar.
 * Sin URL ni formulario no se inventa fuente: devuelve null y la vista lo
 * dice o lo omite según el contexto.
 */
export type AlertSourceLabelInput = {
    sourceUrl: string | null;
    eventForm: string | null;
    eventDateSource: string | null;
    /** Nombre de la fuente tal como lo declara el backend (Reuters, CNMV…). */
    sourceName?: string | null;
};

const SEC_FORM = /^(?:10-K|10-Q|8-K|20-F|6-K)$/;

export function alertSourceLabel(alert: AlertSourceLabelInput): string | null {
    const form = SEC_FORM.test(alert.eventForm ?? '') ? alert.eventForm : null;
    let host: string | null = null;
    if (alert.sourceUrl) {
        try {
            const url = new URL(alert.sourceUrl);
            if (url.protocol === 'https:' || url.protocol === 'http:') {
                host = url.hostname.replace(/^www\./i, '').toLowerCase() || null;
            }
        } catch {
            host = null;
        }
    }
    if (host === 'sec.gov' || host?.endsWith('.sec.gov')) {
        return form ? `SEC EDGAR (${form})` : 'SEC EDGAR';
    }
    // Fuente declarada por el backend antes que el dominio: «Reuters» se
    // lee; «reuters.com» es la URL disfrazada de fuente. Sin nombre
    // declarado se cae al dominio comprobable, nunca se inventa.
    const declared = alert.sourceName?.trim();
    if (declared) return form ? `${declared} (${form})` : declared;
    if (host) return form ? `${host} (${form})` : host;
    if (form) return `SEC (${form})`;
    // GDELT solo consta como fecha de primera detección, no como editor:
    // se nombra como agregador, nunca como fuente de la noticia.
    if (alert.eventDateSource === 'gdelt_first_seen') return 'GDELT';
    return null;
}
