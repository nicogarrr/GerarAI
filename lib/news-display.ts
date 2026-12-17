/**
 * Representación del titular de noticias (quick win UX 4): los titulares
 * de display generados por GerarAI (metadata.headline_from_source ===
 * false, p.ej. «AAPL 8-K presentado ante la SEC») llevan el ticker como
 * prefijo legado F175; cuando la superficie ya muestra el ticker en su
 * propia columna/campo, el prefijo se omite para no pintarlo dos veces.
 * NUNCA se recorta un titular real de la fuente (verbatim), aunque
 * empiece por el ticker: ahí el texto es de la fuente y se respeta.
 */

/**
 * Devuelve el título a pintar junto a un ticker visible aparte.
 * Solo recorta el prefijo «TICKER » cuando headlineFromSource === false
 * (flag persistido en metadata por la ingesta / el script de saneado).
 */
export function newsDisplayTitle(
    title: string,
    ticker: string | null | undefined,
    headlineFromSource: boolean | null | undefined,
    originalHeadline?: string | null,
): string {
    return stripTickerPrefix(
        dedupeRepeatedHeadline(untokenizeHeadline(sourceHeadlineWithoutAddedTicker(title, ticker, headlineFromSource, originalHeadline))),
        ticker,
        headlineFromSource,
    );
}

/**
 * La ingesta antepone el ticker al texto guardado (F175). Si el titular
 * original de la fuente ya está persistido y el título guardado es exactamente
 * «TICKER » + ese original, se pinta el original: es el verbatim de la fuente y
 * evita repetir el ticker (ya visible en su columna). Un titular que de origen
 * empieza por el ticker no cumple la condición y se respeta.
 */
function sourceHeadlineWithoutAddedTicker(
    title: string,
    ticker: string | null | undefined,
    headlineFromSource: boolean | null | undefined,
    originalHeadline: string | null | undefined,
): string {
    const original = originalHeadline?.trim();
    const normalizedTicker = ticker?.trim().toUpperCase();
    if (headlineFromSource === false || !original || !normalizedTicker) return title;
    const trimmed = title.trimStart();
    if (!trimmed.toUpperCase().startsWith(`${normalizedTicker} `)) return title;
    const rest = trimmed.slice(normalizedTicker.length + 1);
    return rest.toLowerCase().startsWith(original.toLowerCase()) ? original : title;
}

/**
 * Algunos titulares llegan de la fuente (GDELT) tokenizados con espacios
 * alrededor de la puntuación: «AST SpaceMobile , Inc . ( ASTS )». Solo al
 * PINTAR se recoloca la puntuación («AST SpaceMobile, Inc. (ASTS)»); el texto
 * guardado sigue siendo el verbatim de la fuente (procedencia).
 */
export function untokenizeHeadline(title: string): string {
    return title
        .replace(/\s+([,.;:!?])(?=\s|$)/g, '$1')
        .replace(/\(\s+/g, '(')
        .replace(/\s+\)/g, ')')
        .replace(/[ \t]{2,}/g, ' ');
}

function stripTickerPrefix(
    title: string,
    ticker: string | null | undefined,
    headlineFromSource: boolean | null | undefined,
): string {
    if (headlineFromSource !== false || !ticker) return title;
    const normalizedTicker = ticker.trim().toUpperCase();
    if (!normalizedTicker) return title;
    const trimmed = title.trimStart();
    if (!trimmed.toUpperCase().startsWith(`${normalizedTicker} `)) return title;
    return trimmed.slice(normalizedTicker.length + 1);
}

/** Una noticia con la traducción atribuida cacheada por GerarAI (la que
 *  NewsHeadline pide al backend cuando el titular entra en pantalla). */
export type NewsDedupeEvent = {
    title?: string | null;
    url?: string | null;
    original_headline?: string | null;
    headline_translation?: { text?: string | null } | null;
    /** Ticker/fuente del evento, solo para normalizar la clave: la misma
     *  historia sindicada llega como «ASTS: …», «… - Reuters» y «…» y sin
     *  esto salía tres veces en la ficha. */
    ticker?: string | null;
    source?: string | null;
    /** Fecha del hecho (ISO) y cobertura ya agrupada por el servidor:
     *  permiten agrupar reescrituras del mismo hecho sin perder fuentes. */
    date?: string | null;
    coverage_count?: number | null;
    coverage?: Array<{ source?: string | null; url?: string | null; title?: string | null }> | null;
};

function headlineKey(value: string | null | undefined): string {
    return (value ?? '')
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, ' ')
        .trim();
}

/** Claves de deduplicación de una noticia (identidad, nunca similitud):
 *  - `t:` título, titular original de la fuente y traducción española
 *    atribuida cacheada, todos normalizados (sin mayúsculas, tildes ni
 *    puntuación). La traducción comparte el espacio `t:` porque es la
 *    traducción atribuida de ESE evento: si coincide exactamente con el
 *    titular de otro evento, ambos son la misma historia en dos idiomas
 *    (pares ES/EN del mismo medio, QA ASTS 21-oct-2026). Solo la igualdad
 *    exacta agrupa; textos parecidos sin coincidir no se juntan.
 *  - `u:` URL sin parámetros. */
export function newsDedupeKeys(event: NewsDedupeEvent): string[] {
    const keys: string[] = [];
    const tickerKey = headlineKey(event.ticker);
    const sourceKey = headlineKey(event.source);
    for (const value of [event.title, event.original_headline, event.headline_translation?.text]) {
        let title = headlineKey(value);
        if (!title) continue;
        // Prefijo ticker y sufijo fuente son envoltorio del proveedor, no
        // identidad de la historia (stripLeadingTicker/stripSourceSuffix
        // ya los quitan al pintar). Solo se recortan si coinciden con el
        // ticker/fuente declarados del propio evento.
        if (tickerKey && title.startsWith(`${tickerKey} `)) title = title.slice(tickerKey.length + 1);
        if (sourceKey && title.endsWith(` ${sourceKey}`)) title = title.slice(0, -(sourceKey.length + 1));
        if (title) keys.push(`t:${title}`);
    }
    if (event.url) {
        try {
            const parsed = new URL(event.url);
            keys.push(`u:${parsed.hostname.replace(/^www\./, '')}${parsed.pathname.replace(/\/+$/, '')}`);
        } catch {
            keys.push(`u:${event.url.trim()}`);
        }
    }
    return keys;
}

const HEADLINE_STOPWORDS = new Set([
    'the', 'a', 'an', 'and', 'or', 'of', 'to', 'in', 'on', 'for', 'with', 'as', 'at', 'by',
    'el', 'la', 'los', 'las', 'un', 'una', 'de', 'del', 'al', 'y', 'o', 'en', 'con', 'por',
    'para', 'que', 'se', 'su', 'es', 'tras', 'ante', 'segun', 'mas', 'sobre', 'entre',
]);

function headlineTokens(event: NewsDedupeEvent): Set<string> {
    const text = headlineKey(event.original_headline ?? event.title);
    const ticker = headlineKey(event.ticker);
    return new Set(text.split(' ').filter(
        (token) => token.length > 2 && token !== ticker && !HEADLINE_STOPWORDS.has(token),
    ));
}

/** Misma historia reescrita por otro medio (duplicado BN sin agrupar,
 *  auditoría 2026-12-15): mismo ticker base (BN/BN.TO), dentro de 48 h y
 *  solape fuerte de tokens del titular. Sin ticker o sin fecha no se
 *  agrupa por similitud: solo manda la identidad exacta. */
function sameStoryRewrite(a: NewsDedupeEvent, b: NewsDedupeEvent): boolean {
    const base = (ticker: string | null | undefined) => (ticker ?? '').trim().toUpperCase()
        .replace(/\.(MC|L|DE|PA|AS|MI|SW|VI|BR|LS|IR|HE|OL|ST|CO|TO|AX|HK|T|KS|SA|MX|BA|SN)$/, '');
    const tickerA = base(a.ticker);
    if (!tickerA || tickerA !== base(b.ticker)) return false;
    const atA = Date.parse(a.date ?? '');
    const atB = Date.parse(b.date ?? '');
    if (!Number.isFinite(atA) || !Number.isFinite(atB)) return false;
    if (Math.abs(atA - atB) > 48 * 60 * 60 * 1000) return false;
    const tokensA = headlineTokens(a);
    const tokensB = headlineTokens(b);
    if (tokensA.size < 4 || tokensB.size < 4) return false;
    const shared = [...tokensA].filter((token) => tokensB.has(token)).length;
    if (shared < 3) return false;
    const jaccard = shared / (tokensA.size + tokensB.size - shared);
    const containment = shared / Math.min(tokensA.size, tokensB.size);
    return jaccard >= 0.55 || containment >= 0.8;
}

/** Orden cronológico estricto del flujo (auditoría 2026-12-15: salía
 *  14, 29, 37, 51, 39 min porque la materialidad reordenaba dentro de
 *  la hora). Fecha descendente; sin fecha parseable, al final en su
 *  orden de llegada; empate, orden de llegada. No muta la entrada. */
export function sortNewsChronological<T extends { date?: string | null }>(events: T[]): T[] {
    return events
        .map((event, index) => ({ event, index, at: Date.parse(event.date ?? '') }))
        .sort((a, b) => {
            const aOk = Number.isFinite(a.at);
            const bOk = Number.isFinite(b.at);
            if (aOk && bOk && a.at !== b.at) return b.at - a.at;
            if (aOk !== bOk) return aOk ? -1 : 1;
            return a.index - b.index;
        })
        .map(({ event }) => event);
}

/** Quita noticias repetidas por identidad (ver newsDedupeKeys) y agrupa
 *  reescrituras del mismo hecho (sameStoryRewrite), conservando la
 *  primera aparición: el orden de entrada decide cuál sobrevive (el
 *  flujo entra cronológico, la ficha por materialidad). La copia
 *  absorbida suma a coverage_count/coverage cuando el representante ya
 *  trae ese contrato («N fuentes»), nunca se pierde en silencio. Los
 *  originales no se borran: solo se dejan de pintar en esta lista. */
export function dedupeNewsEvents<T extends NewsDedupeEvent>(events: T[]): T[] {
    const seen = new Set<string>();
    const out: T[] = [];
    for (const event of events) {
        const keys = newsDedupeKeys(event);
        const representative = keys.some((key) => seen.has(key))
            ? out.find((kept) => newsDedupeKeys(kept).some((key) => keys.includes(key)))
            : out.find((kept) => sameStoryRewrite(kept, event));
        if (representative) {
            keys.forEach((key) => seen.add(key));
            if ('coverage_count' in representative || 'coverage' in representative) {
                const absorbed = Math.max(1, event.coverage_count ?? 1);
                representative.coverage_count = Math.max(1, representative.coverage_count ?? 1) + absorbed;
                representative.coverage = [
                    ...(representative.coverage ?? []),
                    ...(event.coverage ?? []),
                    { source: event.source ?? null, url: event.url ?? null, title: event.original_headline ?? event.title ?? null },
                ];
            }
            continue;
        }
        keys.forEach((key) => seen.add(key));
        out.push(event);
    }
    return out;
}

/** Composición única de toda lista de noticias pintada (portada y ficha):
 *  primero orden cronológico estricto y después deduplicar, para que el
 *  representante de cada historia sea su copia más reciente. Componerlo
 *  en cada superficie divergió: la portada ordenaba y la ficha no, y en
 *  la ficha salían fechas que subían y bajaban con el duplicado viejo
 *  como representante (auditoría 2026-12-17). */
export function orderedDedupedNewsEvents<T extends NewsDedupeEvent>(events: T[]): T[] {
    return dedupeNewsEvents(sortNewsChronological(events));
}

/** Noticias de la guía que ya se ven en otra lista de la misma página: la
 *  guía no las repite en «Últimas noticias atribuidas». En la ficha, el flujo
 *  de noticias (#noticias) y la guía (#cambios) viven en la misma pestaña
 *  (Datos y fuentes) y listaban el mismo titular dos veces (auditoría A10:
 *  la noticia de Nintendo salía en «Flujo de eventos» y en «Últimas noticias
 *  atribuidas»). Mismo criterio de identidad que dedupeNewsEvents (titular
 *  normalizado o URL sin parámetros); la guía trae la URL en `source_url`. */
export function excludeShownGuideNews<T extends { title?: string | null; source_url?: string | null }>(items: T[], shown: NewsDedupeEvent[]): T[] {
    const shownKeys = new Set(shown.flatMap((event) => newsDedupeKeys(event)));
    return items.filter((item) => !newsDedupeKeys({ title: item.title, url: item.source_url ?? null }).some((key) => shownKeys.has(key)));
}

/**
 * Dedup del feed de Inicio (pedido de Nico 1-nov-2026: la app de referencia
 * enseñaba el mismo titular dos veces). Mismo criterio que dedupeNewsEvents
 * (titular normalizado o URL), sobre artículos Finnhub ({headline, url}).
 */
export function dedupeArticles<T extends { headline?: string | null; url?: string | null }>(items: T[]): T[] {
    return dedupeNewsEvents(items.map((item) => ({ item, title: item.headline ?? '', url: item.url ?? undefined }))).map(
        (row) => row.item,
    );
}

function escapeRegExp(value: string): string {
    return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Sufijo « - Fuente» pegado al titular por el proveedor (p.ej.
 * «... - Reuters»): la fuente ya se pinta en su propio campo, así que al
 * PINTAR se recorta solo cuando coincide con ella. El texto guardado no
 * se toca (procedencia).
 */
export function stripSourceSuffix(title: string, source: string | null | undefined): string {
    const src = source?.trim();
    if (!src) return title;
    const suffix = new RegExp(`\\s*[-–—]\\s*${escapeRegExp(src)}\\.?\\s*$`, 'i');
    return title.replace(suffix, '').trim();
}

/**
 * Ticker pegado delante del titular («ASTS: ...», «ASTS - ...», «(ASTS) ...»):
 * la tarjeta ya muestra el ticker en su insignia, así que al pintar se quita
 * el duplicado. Solo con separador explícito o paréntesis: un titular real
 * que empiece por una palabra igual al ticker sin separador se respeta.
 */
export function stripLeadingTicker(title: string, ticker: string | null | undefined): string {
    const t = ticker?.trim().toUpperCase();
    if (!t) return title;
    const parenthesized = new RegExp(`^\\(${escapeRegExp(t)}\\)\\s+`, 'i');
    const separated = new RegExp(`^${escapeRegExp(t)}\\s*[:·—–-]\\s+`, 'i');
    return title.replace(parenthesized, '').replace(separated, '').trim();
}


/** Legacy ingestion joined identical title and summary. Remove only exact
 * repeated whole headlines, never repeated words within a real headline. */
export function dedupeRepeatedHeadline(title: string): string {
    const words = title.trim().split(/\s+/);
    for (let size = 4; size <= words.length / 2; size++) {
        if (words.length % size !== 0) continue;
        const first = words.slice(0, size).join(' ');
        if (words.every((word, index) => word === words[index % size])) return first;
    }
    return title;
}
