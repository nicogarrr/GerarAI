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

// Formulario SEC tal como lo guarda el motor, con su enmienda («8-K/A»)
// y variantes de caja/prefijo («form 8-k»): sin normalizar, la enmienda
// perdía el formulario y la etiqueta quedaba genérica.
const SEC_FORM = /^(?:10-K|10-Q|8-K|20-F|6-K)(?:\/A)?$/;

function normalizedSecForm(value: string | null): string | null {
    const form = (value ?? '').trim().toUpperCase().replace(/^FORM\s+/, '');
    return SEC_FORM.test(form) ? form : null;
}

// Nombre declarado que afirma ser la SEC: solo se cree si el enlace lo
// corrobora (sec.gov) o no hay enlace que lo desmienta. Una noticia de
// un medio sobre un 8-K enlaza al medio, no a EDGAR: etiquetarla
// «SEC EDGAR (8-K)» o «fool.com (8-K)» presentaba como filing oficial
// lo que el usuario abre en un tercero (re-test 2026-12-19).
const DECLARED_SEC = /^(?:sec|edgar|sec[\s-]+edgar)$/i;

export function alertSourceLabel(alert: AlertSourceLabelInput): string | null {
    const form = normalizedSecForm(alert.eventForm);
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
    if (declared && !DECLARED_SEC.test(declared)) return declared;
    if (declared && !host && !form) return declared;
    if (host) return host;
    if (form) return `SEC (${form})`;
    // GDELT solo consta como fecha de primera detección, no como editor:
    // se nombra como agregador, nunca como fuente de la noticia.
    if (alert.eventDateSource === 'gdelt_first_seen') return 'GDELT';
    return null;
}
