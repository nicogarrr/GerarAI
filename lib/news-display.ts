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
    /** Resumen/cuerpo ingerido y su traducción cacheada: la misma nota de
     *  prensa sindicada llega con titulares reescritos o truncados pero el
     *  mismo contenido (duplicados FirstNet en la ficha ASTS,
     *  auditoría 2026-12-17); sin esto solo mandaba el titular. */
    summary?: string | null;
    summary_translation?: { text?: string | null } | null;
    description?: string | null;
    content?: string | null;
    /** Ticker/fuente del evento, solo para normalizar la clave: la misma
     *  historia sindicada llega como «ASTS: …», «… - Reuters» y «…» y sin
     *  esto salía tres veces en la ficha. */
    ticker?: string | null;
    source?: string | null;
    /** Fecha del hecho (ISO) y cobertura ya agrupada por el servidor:
     *  permiten agrupar reescrituras del mismo hecho sin perder fuentes. */
    date?: string | null;
    coverage_count?: number | null;
    coverage?: Array<{ source?: string | null; url?: string | null; title?: string | null; ticker?: string | null }> | null;
    /** Cifras de la fila tal como las sirve el backend: al agrupar en
     *  cliente se agregan a nivel de historia (ver dedupeNewsEvents),
     *  no quedan las de la copia representante por casualidad. */
    materiality_score?: number | null;
    impact_direction?: string | null;
    requires_update?: boolean | null;
    /** Tipo de evento de la fila: al agrupar se sirve el de la
     *  historia (ver dedupeNewsEvents), no el de una sola copia. */
    event_type?: string | null;
};

/** Tickers relacionados tal como los entrega el agregador: Finnhub manda
 *  la lista separada por comas («AAPL,MSFT») en `related`, no un ticker.
 *  Tratarla como un símbolo inventaba una atribución («AAPL,MSFT» como
 *  insignia/enlace), rompía el ancla de dedupe y dejaba la historia fuera
 *  de la cola de su empresa en la selección. Se parsea una sola vez aquí
 *  y lo usan insignia, dedupe y selección: mismo criterio en todas. */
export function parseRelatedTickers(related: string | null | undefined): string[] {
    const seen = new Set<string>();
    for (const part of (related ?? '').split(/[,;|]/)) {
        const ticker = part.trim().toUpperCase();
        if (!/^[A-Z0-9][A-Z0-9.\-^=\/]*$/.test(ticker) || seen.has(ticker)) continue;
        seen.add(ticker);
    }
    return [...seen];
}

/** Base sin sufijo de bolsa («IBE.MC» -> «IBE»): la misma empresa llega
 *  con y sin sufijo según la fuente y debe casar en atribución/dedupe. */
export function tickerBase(ticker: string | null | undefined): string {
    return (ticker ?? '').trim().toUpperCase()
        .replace(/\.(MC|L|DE|PA|AS|MI|SW|VI|BR|LS|IR|HE|OL|ST|CO|TO|AX|HK|T|KS|SA|MX|BA|SN)$/, '');
}

/**
 * Ticker único trazable para un chip: el campo debe traer UN símbolo.
 * Una lista de relacionados («AAPL,MSFT») no dice cuál es el principal:
 * pintar el primero como principal (o enlazar la lista entera) afirma
 * una atribución que el dato no respalda, así que se omite el chip.
 */
export function singleNewsTicker(value: string | null | undefined): string | null {
    const tickers = parseRelatedTickers(value);
    return tickers.length === 1 ? tickers[0] : null;
}

/**
 * Materialidad pintable: solo una puntuación real dentro de la escala
 * 0-10 del motor. Un 0 heredado/sin evaluar no es «baja» y un valor
 * fuera de escala (p. ej. 90) no se recorta a 10/10 «alta»: sin dato
 * válido no hay indicador, nunca una cifra inventada por el recorte.
 */
export function validMaterialityScore(score: unknown): number | null {
    return typeof score === 'number' && Number.isFinite(score) && score > 0 && score <= 10
        ? score
        : null;
}

/**
 * Dirección de impacto pintable como chip. El motor devuelve «neutral»
 * cuando NO encuentra términos direccionales: eso es ausencia de
 * evidencia, no un sentimiento neutro medido, y un código desconocido
 * tampoco se humaniza como si fuera una clasificación. Solo positivo,
 * negativo o mixto (con términos de ambos signos) llevan chip; el
 * detalle de contexto sigue declarando el valor servido.
 */
export function newsImpactDirection(
    value: string | null | undefined,
): 'positive' | 'negative' | 'mixed' | null {
    return value === 'positive' || value === 'negative' || value === 'mixed' ? value : null;
}

const SOURCE_PLACEHOLDERS = new Set([
    '', 'unknown', 'desconocida', 'desconocido', 'n/a', 'n/d', 'none', 'null', '-',
    // Etiquetas que el propio frontend inventaba cuando el proveedor no
    // daba fuente: no son un medio y no cuentan como fuente distinta.
    'noticia de la empresa', 'noticia de mercado',
]);

function sourceKey(source: string | null | undefined): string | null {
    const key = (source ?? '')
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, ' ')
        .trim();
    return SOURCE_PLACEHOLDERS.has(key) ? null : key;
}

/**
 * Fuentes DISTINTAS y nombradas de una historia agrupada: la del
 * representante más las de su cobertura. `coverage_count` cuenta
 * copias agrupadas, no medios: tres republicaciones del mismo medio
 * no son «3 fuentes». Sin lista de cobertura trazable el conteo es 1
 * (solo la fuente visible) y el chip se omite.
 */
export function distinctNewsSourceCount(event: {
    source?: string | null;
    coverage?: Array<{ source?: string | null }> | null;
}): number {
    const keys = new Set<string>();
    const own = sourceKey(event.source);
    if (own) keys.add(own);
    for (const item of event.coverage ?? []) {
        const key = sourceKey(item.source);
        if (key) keys.add(key);
    }
    return keys.size;
}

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
 *  - `c:` contenido (resumen/cuerpo) normalizado con sustancia.
 *  - `u:` URL canónica sin presentación (www/m/mobile/amp, sufijos
 *    /amp/.amp/.html/index.html, percent-encoding), conservando los
 *    parámetros con significado (espejo de canonical_url_key del
 *    backend): `?id=1` y `?id=2` son artículos distintos y la raíz del
 *    dominio sin parámetros no identifica ninguno. La identidad por URL
 *    no lleva ámbito de ticker: el mismo artículo atribuido a dos
 *    empresas es el mismo artículo. */
/** Variantes de la fuente declarada tal como aparece pegada al titular:
 *  «PR Newswire» / «PRNewswire» / «prnewswire.com» son el mismo envoltorio. */
function sourceKeyVariants(source: string | null | undefined): string[] {
    const base = headlineKey(source);
    if (!base) return [];
    const variants = new Set([base, base.replace(/ /g, '')]);
    const withoutDomain = base.replace(/ (com|net|org|es|io|co|uk)$/, '');
    variants.add(withoutDomain);
    variants.add(withoutDomain.replace(/ /g, ''));
    return [...variants].filter(Boolean).sort((a, b) => b.length - a.length);
}

function stripTitleWrapping(title: string, tickerKeys: string[], sourceVariants: string[]): string {
    let out = title;
    for (const tickerKey of tickerKeys) {
        if (tickerKey && out.startsWith(`${tickerKey} `)) {
            out = out.slice(tickerKey.length + 1);
            break;
        }
    }
    for (const variant of sourceVariants) {
        if (out.endsWith(` ${variant}`)) {
            out = out.slice(0, -(variant.length + 1));
            break;
        }
    }
    return out.trim();
}

/** Parámetros de seguimiento que no identifican el artículo (espejo de
 *  _TRACKING_PARAMS en data-engine/app/services/news_story_cluster.py). */
const TRACKING_PARAMS = new Set([
    'utm', 'fbclid', 'gclid', 'dclid', 'msclkid', 'ref', 'ref_src', 'source',
    'cmpid', 'icid', 'mc_cid', 'mc_eid', '_ga', 'output', 'outputtype',
    'amp', 'amp_markup', 'guccounter', 'guce_referrer',
    'guce_referrer_sig', 'soc_src', 'soc_trk',
]);

export function newsDedupeKeys(event: NewsDedupeEvent): string[] {
    const keys = new Set<string>();
    const tickerKeys = parseRelatedTickers(event.ticker).map(headlineKey);
    const sourceVariants = sourceKeyVariants(event.source);
    const titleKeys: string[] = [];
    for (const value of [event.title, event.original_headline, event.headline_translation?.text]) {
        if (!value?.trim()) continue;
        const raw = dedupeRepeatedHeadline(value.trim());
        const full = headlineKey(raw);
        if (!full) continue;
        // Titular completo y sin envoltorio (prefijo ticker / sufijo
        // fuente declarados): claves extra solo agrupan si el resto
        // coincide exactamente con otro titular, nunca por parecido.
        const candidates = new Set([full, stripTitleWrapping(full, tickerKeys, sourceVariants)]);
        // Prefijo ticker con separador aunque el evento no declare
        // ticker (una copia llega clasificada y la otra no):
        // «ASTS: …», «(ASTS) …» son envoltorio del proveedor.
        const prefixed = /^\(?[A-Z][A-Z0-9.]{0,9}\)?\s*(?:[:\u00b7]|\s[-\u2013\u2014])\s+(.+)$/.exec(raw);
        if (prefixed) candidates.add(stripTitleWrapping(headlineKey(prefixed[1]), tickerKeys, sourceVariants));
        // Sufijo de fuente tras separador aunque la fuente declarada sea
        // otra (sindicación: «… - Business Wire» servido por Yahoo):
        // solo si el sufijo es corto y el resto es un titular completo.
        const segments = raw.split(/\s+[-\u2013\u2014|]\s+/);
        if (segments.length > 1) {
            const suffixWords = headlineKey(segments[segments.length - 1]).split(' ').filter(Boolean);
            const rest = headlineKey(segments.slice(0, -1).join(' '));
            if (suffixWords.length >= 1 && suffixWords.length <= 5 && rest.split(' ').length >= 4) {
                candidates.add(stripTitleWrapping(rest, tickerKeys, sourceVariants));
            }
        }
        for (const candidate of candidates) {
            if (candidate) {
                keys.add(`t:${candidate}`);
                titleKeys.push(candidate);
            }
        }
    }
    // Contenido: resumen/cuerpo normalizado. Solo con sustancia
    // (>= 10 palabras): un resumen genérico corto («la acción sube»)
    // se repite entre historias distintas y no es identidad. Variante
    // sin el titular pegado delante (title+summary legacy).
    for (const value of [event.summary, event.summary_translation?.text, event.description, event.content]) {
        const normalized = headlineKey(value);
        if (!normalized) continue;
        const variants = new Set([normalized]);
        for (const titleKey of titleKeys) {
            if (normalized.startsWith(`${titleKey} `)) variants.add(normalized.slice(titleKey.length + 1));
        }
        for (const variant of variants) {
            if (variant.length >= 60 && variant.split(' ').length >= 10) keys.add(`c:${variant}`);
        }
    }
    if (event.url) {
        try {
            const parsed = new URL(event.url);
            let pathname = parsed.pathname;
            try { pathname = decodeURIComponent(pathname); } catch { /* ruta tal cual */ }
            pathname = pathname.replace(/\/{2,}/g, '/').replace(/\/+$/, '');
            // Sufijos de formato del mismo artículo, en bucle («/amp.html»
            // -> «/amp» -> «»): espejo de _FORMAT_SUFFIX del backend.
            for (;;) {
                const withoutSuffix = pathname
                    .replace(/\/(?:amp|index\.html?)$|\.(?:amp|html?)$/i, '')
                    .replace(/\/+$/, '');
                if (withoutSuffix === pathname) break;
                pathname = withoutSuffix;
            }
            // Parámetros con significado ordenados; los de seguimiento
            // (utm_*, fbclid, ref…) no distinguen una copia de otra.
            // Misma lista que canonical_url_key en news_story_cluster.py.
            const params = [...parsed.searchParams.entries()]
                .filter(([key]) => !key.toLowerCase().startsWith('utm_')
                    && !TRACKING_PARAMS.has(key.toLowerCase()))
                .sort(([keyA, valueA], [keyB, valueB]) => (keyA < keyB ? -1 : keyA > keyB ? 1 : valueA < valueB ? -1 : valueA > valueB ? 1 : 0));
            const query = new URLSearchParams(params).toString();
            // La raíz sin parámetros no identifica ningún artículo: dos
            // noticias enlazadas a la portada del medio no son la misma.
            if (pathname || query) {
                // Subdominios de presentación (www/m/mobile/amp), en bucle
                // y solo si queda un dominio registrable: «m.com» es un
                // dominio, no la presentación móvil de «com». Espejo de
                // _PRESENTATION_SUBDOMAINS del backend.
                let host = parsed.hostname.toLowerCase();
                for (;;) {
                    const prefix = ['www.', 'm.', 'mobile.', 'amp.']
                        .find((candidate) => host.startsWith(candidate)
                            && host.slice(candidate.length).includes('.'));
                    if (!prefix) break;
                    host = host.slice(prefix.length);
                }
                keys.add(`u:${host}${pathname || '/'}${query ? `?${query}` : ''}`);
            }
        } catch {
            keys.add(`u:${event.url.trim()}`);
        }
    }
    // Identidad transitiva: las copias que el servidor ya absorbió en
    // `coverage` siguen identificando a la historia. Sin esto, una
    // tercera copia idéntica a la absorbida (misma URL o titular) no
    // casaba con el representante visible y se pintaba duplicada.
    for (const absorbed of event.coverage ?? []) {
        for (const key of newsDedupeKeys({
            title: absorbed.title ?? null,
            url: absorbed.url ?? null,
            source: absorbed.source ?? null,
            ticker: event.ticker ?? null,
        })) {
            keys.add(key);
        }
    }
    return [...keys];
}

const HEADLINE_STOPWORDS = new Set([
    'the', 'a', 'an', 'and', 'or', 'of', 'to', 'in', 'on', 'for', 'with', 'as', 'at', 'by',
    'el', 'la', 'los', 'las', 'un', 'una', 'de', 'del', 'al', 'y', 'o', 'en', 'con', 'por',
    'para', 'que', 'se', 'su', 'es', 'tras', 'ante', 'segun', 'mas', 'sobre', 'entre',
]);

function headlineTokens(event: NewsDedupeEvent): Set<string> {
    const text = headlineKey(event.original_headline ?? event.title);
    const tickers = new Set(parseRelatedTickers(event.ticker)
        .flatMap((ticker) => headlineKey(ticker).split(' ')));
    return new Set(text.split(' ').filter(
        (token) => token.length > 2 && !tickers.has(token) && !HEADLINE_STOPWORDS.has(token),
    ));
}

function contentTokenSets(event: NewsDedupeEvent): Set<string>[] {
    // Todas las variantes (original y traducción): quedarse solo con la
    // más larga perdería el par EN/EN si la traducción ES es más larga.
    return [event.summary, event.summary_translation?.text, event.description, event.content]
        .map((value) => new Set(headlineKey(value).split(' ').filter(
            (token) => token.length > 2 && !HEADLINE_STOPWORDS.has(token),
        )))
        .filter((tokens) => tokens.size > 0);
}

function tokenOverlap(a: Set<string>, b: Set<string>): { shared: number; containment: number; jaccard: number } {
    const shared = [...a].filter((token) => b.has(token)).length;
    return {
        shared,
        containment: shared / Math.max(1, Math.min(a.size, b.size)),
        jaccard: shared / Math.max(1, a.size + b.size - shared),
    };
}

function daysApart(a: NewsDedupeEvent, b: NewsDedupeEvent): number | null {
    const atA = Date.parse(a.date ?? '');
    const atB = Date.parse(b.date ?? '');
    if (!Number.isFinite(atA) || !Number.isFinite(atB)) return null;
    return Math.abs(atA - atB) / (24 * 60 * 60 * 1000);
}

/** Misma historia reescrita por otro medio (duplicado BN sin agrupar,
 *  auditoría 2026-12-15) o republicada por el mismo (duplicados
 *  FirstNet en ASTS, 2026-12-17: mismo titular/fuente con una copia
 *  truncada, sin ticker o días después, fuera de la ventana de 48 h).
 *  Agrupa solo con solape fuerte y un ancla compartida (ticker, fuente
 *  o ventana de 7 días); el contenido casi idéntico agrupa aunque el
 *  titular venga reescrito. Parecidos sin ancla no se juntan. */
export function sameStoryRewrite(a: NewsDedupeEvent, b: NewsDedupeEvent): boolean {
    // Reescritura en cadena: la copia nueva puede parecerse a una ya
    // absorbida en `coverage` y no al representante visible (cada
    // republicación reescribe un poco más). Mismo umbral fuerte contra
    // el titular absorbido, con el ticker/fecha del representante como
    // ancla (coverage no trae fecha propia).
    for (const absorbed of a.coverage ?? []) {
        if (absorbed.title && sameStoryRewrite(
            { title: absorbed.title, source: absorbed.source ?? null, ticker: a.ticker ?? null, date: a.date ?? null },
            b,
        )) return true;
    }
    for (const absorbed of b.coverage ?? []) {
        if (absorbed.title && sameStoryRewrite(
            a,
            { title: absorbed.title, source: absorbed.source ?? null, ticker: b.ticker ?? null, date: b.date ?? null },
        )) return true;
    }
    // Cifras distintas en el titular = hechos distintos (precio objetivo
    // 110 frente a 95, actualización 1 frente a 2): la plantilla del
    // resumen compartida no los funde. La identidad exacta (URL/titular/
    // contenido) ya casó antes por claves, esto solo frena la similitud.
    const numbers = (event: NewsDedupeEvent) => new Set(
        headlineKey(event.original_headline ?? event.title).split(' ')
            .filter((token) => /^\d+$/.test(token)),
    );
    const numbersA = numbers(a);
    const numbersB = numbers(b);
    if (numbersA.size > 0 && numbersB.size > 0
        && ![...numbersA].some((token) => numbersB.has(token))) return false;
    const basesA = new Set(parseRelatedTickers(a.ticker).map(tickerBase));
    const sameTicker = parseRelatedTickers(b.ticker)
        .some((ticker) => basesA.has(tickerBase(ticker)));
    const sourcesA = new Set(sourceKeyVariants(a.source));
    const sameSource = sourceKeyVariants(b.source).some((variant) => sourcesA.has(variant));
    const apart = daysApart(a, b);
    const withinWeek = apart === null || apart <= 7;

    // Contenido: la nota de prensa sindicada/truncada conserva casi
    // todos los tokens del resumen aunque cambie el titular. El
    // boilerplate compartido entre notas distintas queda muy por
    // debajo de 0,9 de contención.
    for (const contentA of contentTokenSets(a)) {
        for (const contentB of contentTokenSets(b)) {
            if (Math.min(contentA.size, contentB.size) < 20) continue;
            const { containment } = tokenOverlap(contentA, contentB);
            if (containment >= 0.9 && (withinWeek || containment >= 0.97)) return true;
        }
    }

    const tokensA = headlineTokens(a);
    const tokensB = headlineTokens(b);
    if (tokensA.size < 4 || tokensB.size < 4) return false;
    const { shared, containment, jaccard } = tokenOverlap(tokensA, tokensB);
    if (shared < 3) return false;
    // Titular truncado/envuelto: casi todos los tokens del corto están
    // en el largo, con ancla de ticker, fuente o semana.
    if (shared >= 5 && containment >= 0.92 && (sameTicker || sameSource || withinWeek)) return true;
    // Republicación del mismo medio o del mismo ticker dentro de la
    // semana (antes solo 48 h y solo con ticker: la copia FirstNet
    // sin ticker o a los 3 días escapaba).
    if ((sameSource || sameTicker) && withinWeek && shared >= 4 && containment >= 0.8) return true;
    if (!sameTicker || apart === null || apart > 2) return false;
    return jaccard >= 0.55 || containment >= 0.8;
}

/**
 * Jerarquía editorial del titular (espejo de opinion_list_rumor_reason
 * del backend, data-engine/app/services/news_relevance.py): 0 hecho,
 * 1 rumor/nota de analista, 2 opinión/lista. En Inicio/«Hoy» las
 * noticias vienen de agregadores externos sin materialidad del
 * backend, y sin este criterio una lista («5 stocks to buy») o una
 * opinión republicada después ocupaba el hueco de cartera/watchlist
 * y tapaba el hecho de la misma historia al deduplicar.
 */
const ANALYST_ACTION = /\b(?:price target|precio objetivo|target price)\b|\b(?:upgrades?|downgrades?|initiates?|reiterates?|maintains?)\b[^.?!]{0,60}\b(?:rating|coverage|overweight|underweight|outperform|underperform|neutral|buy|sell|hold)\b|\b(?:rating|coverage)\s+(?:upgrade|downgrade|initiated|reiterated)\b|\bPT\s+(?:raised|lowered|cut|hiked|trimmed)\b|\b(?:eleva|recorta|sube|baja|mantiene|reitera)\b[^.?!]{0,40}\b(?:precio objetivo|recomendaci[oó]n)\b/i;
const ANALYST_RESCUE = /\b(?:reports?|reported|beats?|miss(?:es|ed)?|tops?)\b[^.?!]{0,40}\b(?:earnings|revenue|estimates|expectations|results|resultados|ingresos)\b|\b(?:cuts?|raises?|lowers?|withdraws?|recorta|eleva|rebaja)\b[^.?!]{0,30}\b(?:guidance|outlook|forecast|previsiones)\b|\b(?:announces?|agrees?|completes?|anuncia|acuerda|cierra)\b[^.?!]{0,40}\b(?:acquisition|merger|buyback|dividend|adquisici[oó]n|fusi[oó]n|recompra|dividendo)\b|\b(?:lawsuit|antitrust|demanda|despidos|layoffs?)\b/i;
const OPINION_LIST = /^\s*(?:opinion|commentary|opini[oó]n|comentario)\s*[:|\u2013-]|\b(?:i|we)\s+(?:think|believe|expect|would\s+(?:buy|sell|avoid|own))\b|\bwhy\s+(?:i|we)\s+(?:am\s+|are\s+)?(?:buying|selling|avoiding|bullish|bearish)\b|\bwhy\s+i\s+(?:sold|bought)\b|\bmy\s+take\b|\bin\s+my\s+(?:view|opinion)\b|\bcreo\s+que\b|\bpor\s+qu[eé]\s+(?:vender[ií]a|comprar[ií]a|evitar[ií]a)\b|\ben\s+mi\s+opini[oó]n\b|\b(?:is|looks|seems|remains)\s+(?:still\s+)?(?:overvalued|undervalued)\b|\b(?:overvalued|undervalued)\s+stock\b|\b(?:est[aá]|sigue)\s+(?:sobrevalorad[oa]|infravalorad[oa])\b|\btime\s+to\s+(?:sell|buy|trim|exit)\b|\b(?:is|remains)\s+a\s+(?:sell|buy|hold)\b|\bes\s+momento\s+de\s+(?:vender|comprar)\b|\bwhat\s+investors\s+(?:should|need\s+to)\s+(?:know|do)\b|\bqu[eé]\s+deben\s+saber\s+los\s+inversores\b|\bhere'?s\s+why\b[^.?!]{0,60}\b(?:could|might|may|should)\b|\b(?:is|are)\s+[^.?!]{0,60}\b(?:a\s+)?(?:buy|sell|hold)\b[^.?!]{0,30}\?|\bshould\s+(?:you|investors)\s+(?:buy|sell|own|avoid)\b|\bbuy,?\s*sell,?\s*or\s+hold\b|\bbetter\s+buy\b|\bwhich\s+(?:stock\s+)?is\s+(?:the\s+)?(?:better|best)\b|\bprediction\s*[:\-]|\bpredicci[oó]n\s*[:\-]|\b\d{1,2}\s+reasons?\s+to\s+(?:buy|sell|own|avoid)\b|\breasons?\s+to\s+(?:buy|sell)\b[^.?!]{0,40}\bstock\b|\bforget\s+[^.?!]{0,40},\s*buy\b|\bif\s+you(?:'d| had)\s+invested\b|\b(?:smartest|best|top)\b[^.?!]{0,50}\bstocks?\s+to\s+buy\b|\bstocks?\s+to\s+buy\s+(?:right\s+now|now|today|this\s+(?:month|week|year))\b|\btoo\s+late\s+to\s+buy\b|\bworth\s+buying\b|\bwhy\s+[^.?!]{0,60}\bstock\s+is\s+(?:plunging|soaring|surging|sinking|jumping|tumbling)\b|\b(?:top|best)\s+\d{1,2}\s+(?:\w+\s+){0,2}?(?:stocks|shares)\b|\bmejor\s+compra\b|\brazones\s+para\s+(?:comprar|vender)\b|\bqu[eé]\s+acciones\s+comprar\b|^\s*(?:these\s+)?\d{1,2}\s+(?:\w+\s+){0,3}?(?:stocks|shares|etfs?)\b|\b\d{1,2}\s+(?:stocks|shares)\s+(?:that|with|paying|for)\b|\band\s+\d{1,2}\s+other\s+(?:stocks|shares)\b|^\s*(?:estas\s+|los\s+|las\s+)?\d{1,2}\s+(?:\w+\s+){0,2}?(?:acciones|valores|etfs?)\b|\b\d{1,2}\s+(?:acciones|valores)\s+(?:que|con|para|de)\b|\bes\s+momento\s+de\s+comprar\b|\b(?:bull|bear)\s+case\b|\bcaso\s+(?:alcista|bajista)\b|\b(?:screaming|no[-\s]?brainer|still)\s+(?:a\s+)?(?:buy|sell)\b|\b(?:is|remains|looks)\s+(?:still\s+)?(?:a\s+)?(?:screaming\s+|no[-\s]?brainer\s+)?(?:buy|sell|bargain)\b|\b(?:don't|do\s+not|never)\s+buy\b|\bavoid\b[^.?!]{0,40}\b(?:stock|shares)\b|\b(?:looks|seems|is)\s+(?:still\s+)?(?:expensive|cheap)\b|\bmore\s+room\s+to\s+run\b|\bpriced\s+for\s+perfection\b|\b(?:stretched|rich|full|demanding)\s+valuation\b|\bvaluation\s+(?:concern|risk|is\s+(?:stretched|rich|full))\b|\b(?:shares?|stock)\s+(?:is|are|looks?|seems?)\s+(?:still\s+)?(?:overpriced|underpriced|fully\s+valued|too\s+expensive|too\s+cheap|not\s+worth)\b|\bcase\s+(?:against|for)\s+(?:owning|buying|selling)\b|\bupside\s+(?:is\s+)?(?:limited|capped)\b|\brisk[/ ]reward\s+(?:is\s+)?(?:unattractive|poor|unfavorable|unfavourable)\b|\bwhy\b[^.?!]{0,60}\b(?:stock|shares)\b[^.?!]{0,40}\bcould\b|\boportunidad\s+de\s+compra\b|\bno\s+comprar\b/i;
const RUMOR = /\breportedly\b|\brumou?red\b|\brumou?rs?\b|\bspeculat(?:ion|ive)\b|\bse\s+rumorea\b|\brumores\s+de\b|\bespeculaci[oó]n\b|\baccording\s+to\s+(?:sources|people\s+familiar)\b|\bsources\s+(?:say|said|tell)\b|\bpeople\s+familiar\s+with\b|\bseg[uú]n\s+fuentes\b|\bis\s+said\s+to\s+be\b|\b(?:may|might|could)\s+(?:be\s+)?(?:considering|explore|weigh)\b|\bpodr[ií]a\s+estar\s+considerando\b/i;

export function newsGenreTier(headline: string | null | undefined): 0 | 1 | 2 {
    const text = (headline ?? '').trim();
    if (!text) return 0;
    if (OPINION_LIST.test(text)) return 2;
    if (RUMOR.test(text)) return 1;
    if (ANALYST_ACTION.test(text) && !ANALYST_RESCUE.test(text)) return 1;
    return 0;
}

/** Rango material del titular para la SELECCIÓN del agregador (sin
 *  materialidad del backend): 2 hecho duro (resultados/guidance/
 *  operación/demanda/fraude...), 1 hecho operativo (contrato/alianza/
 *  lanzamiento/nombramiento), 0 genérico (movimiento de precio, nota).
 *  Dentro del mismo género editorial, el hecho material ocupa el hueco
 *  antes que el genérico más reciente: antes mandaba solo la fecha y un
 *  «shares edge higher» de hoy dejaba fuera el recorte de guidance de
 *  ayer de la misma empresa. No reordena el flujo pintado (cronológico),
 *  solo decide qué entra al cortar. */
const HARD_FACT = /\b(?:earnings|revenue|results?|guidance|outlook|forecast|dividend|buyback|acquisition|merger|takeover|lawsuit|antitrust|fraud|bankruptcy|layoffs?|recall|approval|approved|fda|sec\s+(?:charges?|investigat\w*)|resultados|ingresos|previsiones|dividendo|recompra|adquisici[oó]n|fusi[oó]n|demanda|fraude|quiebra|despidos|aprobaci[oó]n)\b/i;
const OPERATIONAL_FACT = /\b(?:contract|partnership|agreement|deal|launch(?:es|ed)?|unveils?|appoints?|expands?|opens?|wins?|signs?|contrato|alianza|acuerdo|lanzamiento|nombra|expande|firma|gana)\b/i;

export function newsMaterialityRank(headline: string | null | undefined): 0 | 1 | 2 {
    const text = (headline ?? '').trim();
    if (!text || newsGenreTier(text) === 2) return 0;
    if (HARD_FACT.test(text)) return 2;
    if (OPERATIONAL_FACT.test(text)) return 1;
    return 0;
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
 *  flujo entra cronológico, la ficha por materialidad). Una copia
 *  puente que casa con varios representantes ya visibles los funde en
 *  el primero (cierre transitivo de URL/titular/contenido/firma). La
 *  copia absorbida suma a coverage_count/coverage cuando el
 *  representante ya trae ese contrato («N fuentes»), nunca se pierde
 *  en silencio. Los originales no se borran: solo se dejan de pintar
 *  en esta lista. */
export function dedupeNewsEvents<T extends NewsDedupeEvent>(events: T[]): T[] {
    const out: T[] = [];
    // Copias absorbidas en esta lista, por representante: la identidad
    // exacta ya era transitiva (sus claves identifican a la historia),
    // pero la reescritura solo se comparaba contra el representante y
    // una cadena A~B~C (C parecida a B, ya no a A) dejaba C duplicada.
    const members = new Map<T, NewsDedupeEvent[]>();
    // Claves por objeto, calculadas una vez: la cobertura que un
    // representante gana al absorber queda cubierta por `members`, así
    // que la caché no pierde identidad aunque `coverage` crezca.
    const keyCache = new Map<NewsDedupeEvent, string[]>();
    const keysOf = (event: NewsDedupeEvent): string[] => {
        let keys = keyCache.get(event);
        if (!keys) {
            keys = newsDedupeKeys(event);
            keyCache.set(event, keys);
        }
        return keys;
    };
    const absorbCoverage = (
        representative: T,
        absorbedEvent: NewsDedupeEvent,
        transferContract = false,
    ) => {
        // Al fundir un grupo visible, su contrato «N fuentes» pasa al
        // representante aunque este no lo trajera: si no, la cobertura
        // del grupo fundido se perdería en silencio.
        if (!('coverage_count' in representative || 'coverage' in representative
            || (transferContract
                && ('coverage_count' in absorbedEvent || 'coverage' in absorbedEvent)))) return;
        const absorbed = Math.max(1, absorbedEvent.coverage_count ?? 1);
        representative.coverage_count = Math.max(1, representative.coverage_count ?? 1) + absorbed;
        const absorbedEntry = {
            source: absorbedEvent.source ?? null,
            url: absorbedEvent.url ?? null,
            title: absorbedEvent.original_headline ?? absorbedEvent.title ?? null,
            // Atribución de la copia absorbida: la misma historia llega
            // atribuida al socio del acuerdo y ese ticker no desaparece
            // tras el del representante.
            ticker: absorbedEvent.ticker ?? null,
        };
        representative.coverage = [
            ...(representative.coverage ?? []),
            // Grupo fundido: su representante (más reciente) antes que
            // la cobertura que ya traía absorbida.
            ...(transferContract
                ? [absorbedEntry, ...(absorbedEvent.coverage ?? [])]
                : [...(absorbedEvent.coverage ?? []), absorbedEntry]),
        ];
    };
    for (const event of events) {
        const keySet = new Set(keysOf(event));
        // TODOS los representantes que la copia casa, no solo el
        // primero: puede ser puente entre dos historias ya visibles
        // (URL de una, titular/contenido/firma de la otra, porque cada
        // reescritura se alejó en una dirección) y absorberla en una
        // dejaba la otra pintada como duplicada. Exacta o reescritura,
        // contra representante o cualquier miembro absorbido.
        const matches = out.filter((kept) => {
            const keptMembers = members.get(kept) ?? [];
            return keysOf(kept).some((key) => keySet.has(key))
                || keptMembers.some((member) => keysOf(member).some((key) => keySet.has(key)))
                || sameStoryRewrite(kept, event)
                || keptMembers.some((member) => sameStoryRewrite(member, event));
        });
        if (matches.length === 0) {
            out.push(event);
            continue;
        }
        // Representante por jerarquía editorial, no solo por orden de
        // llegada: la opinión/lista republicada después no tapa el
        // hecho absorbido (ni al revés, un grupo hecho ya visible no
        // se funde dentro de la opinión que hace de puente). Dentro
        // del mismo género manda el orden de entrada (cronológico:
        // la copia más reciente), como hasta ahora.
        const tierOf = (candidate: NewsDedupeEvent) =>
            newsGenreTier(candidate.original_headline ?? candidate.title);
        const all = [...matches, event];
        const bestTier = Math.min(...all.map(tierOf));
        const representative = all.find((candidate) => tierOf(candidate) === bestTier) as T;
        // Cifras de la historia agrupada, espejo del backend
        // (_cluster_served_fields): solo contribuyen las copias del
        // mejor género presente (la opinión absorbida no sube ni tiñe
        // el hecho); materialidad = máxima de esas copias, impacto =
        // «mixed» si conviven positivo y negativo, revisión = la de
        // cualquier copia contribuyente. Sin esto, deduplicar en
        // cliente dejaba el 5/10 sin revisión de la republicación
        // reciente tapando la copia 9/10 de la misma historia.
        const everyone = [...new Set([
            ...all,
            ...all.flatMap((candidate) => members.get(candidate) ?? []),
        ])];
        const contributing = everyone.filter((candidate) => tierOf(candidate) === bestTier);
        const scores = contributing
            .map((candidate) => candidate.materiality_score)
            .filter((score): score is number => typeof score === 'number' && Number.isFinite(score));
        if (scores.length > 0) representative.materiality_score = Math.max(...scores);
        const directions = new Set(contributing
            .map((candidate) => candidate.impact_direction)
            .filter((direction) => direction === 'positive' || direction === 'negative' || direction === 'mixed'));
        if (directions.has('mixed') || (directions.has('positive') && directions.has('negative'))) {
            representative.impact_direction = 'mixed';
        } else if (directions.size === 1) {
            representative.impact_direction = [...directions][0];
        }
        if (contributing.some((candidate) => typeof candidate.requires_update === 'boolean')) {
            representative.requires_update = contributing.some(
                (candidate) => candidate.requires_update === true,
            );
        }
        // Tipo de la historia, espejo del backend
        // (_cluster_served_fields): el tipo específico compartido por
        // las copias contribuyentes; si discrepan (subida y bajada de
        // precio objetivo, demanda y dividendo) ningún tipo único
        // describe el conjunto y se sirve genérico, en vez de pintar
        // «Mixto · Demanda» atribuyendo el clúster a una sola copia.
        const specificTypes = new Set(contributing
            .map((candidate) => candidate.event_type)
            .filter((type): type is string => Boolean(type)
                && type !== 'general_news' && type !== 'unknown'));
        if (contributing.some((candidate) => 'event_type' in candidate)) {
            representative.event_type = specificTypes.size === 1
                ? [...specificTypes][0]
                : 'general_news';
        }
        const firstPosition = Math.min(...matches.map((match) => out.indexOf(match)));
        for (const match of matches) out.splice(out.indexOf(match), 1);
        out.splice(firstPosition, 0, representative);
        // Cierre transitivo: los demás grupos casados y la copia
        // puente se funden en el representante y su identidad pasa a
        // miembros suyos.
        const memberList = [...(members.get(representative) ?? [])];
        for (const other of all) {
            if (other === representative) continue;
            memberList.push(other, ...(members.get(other) ?? []));
            members.delete(other);
            absorbCoverage(representative, other, other !== event);
        }
        members.set(representative, memberList);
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
    return sortNewsChronological(dedupeNewsEvents(sortNewsChronological(events)));
}

/** Noticias de la guía que ya se ven en otra lista de la misma página: la
 *  guía no las repite en «Últimas noticias atribuidas». En la ficha, el flujo
 *  de noticias (#noticias) y la guía (#cambios) viven en la misma pestaña
 *  (Datos y fuentes) y listaban el mismo titular dos veces (auditoría A10:
 *  la noticia de Nintendo salía en «Flujo de eventos» y en «Últimas noticias
 *  atribuidas»). Mismo criterio de identidad que dedupeNewsEvents (titular
 *  normalizado o URL sin parámetros); la guía trae la URL en `source_url`. */
export function excludeShownGuideNews<T extends {
    title?: string | null;
    source_url?: string | null;
    summary?: string | null;
    source?: string | null;
    ticker?: string | null;
    date?: string | null;
}>(items: T[], shown: NewsDedupeEvent[]): T[] {
    const shownKeys = new Set(shown.flatMap((event) => newsDedupeKeys(event)));
    // La guía también se deduplica consigo misma (mismo titular/fuente
    // repetido dentro de «Últimas noticias atribuidas») y contra el
    // flujo manda la misma identidad completa: titular, URL, contenido
    // y reescritura anclada, no solo la clave exacta.
    const unique = dedupeNewsEvents(items.map((item) => ({
        item,
        title: item.title,
        url: item.source_url ?? null,
        summary: item.summary ?? null,
        source: item.source ?? null,
        ticker: item.ticker ?? null,
        date: item.date ?? null,
    }))).map((row) => row.item);
    return unique.filter((item) => {
        const event: NewsDedupeEvent = {
            title: item.title,
            url: item.source_url ?? null,
            summary: item.summary ?? null,
            source: item.source ?? null,
            ticker: item.ticker ?? null,
            date: item.date ?? null,
        };
        if (newsDedupeKeys(event).some((key) => shownKeys.has(key))) return false;
        return !shown.some((shownEvent) => sameStoryRewrite(shownEvent, event));
    });
}

/**
 * Dedup del feed de Inicio (pedido de Nico 1-nov-2026: la app de referencia
 * enseñaba el mismo titular dos veces). Mismo criterio que dedupeNewsEvents
 * (titular normalizado o URL), sobre artículos Finnhub ({headline, url}).
 */
export function dedupeArticles<T extends {
    headline?: string | null;
    url?: string | null;
    summary?: string | null;
    source?: string | null;
    datetime?: number | null;
    related?: string | null;
}>(items: T[]): T[] {
    // Representante = copia más reciente (orden cronológico antes de
    // deduplicar, como orderedDedupedNewsEvents): el agregador mezclaba
    // fuentes sin ordenar y sobrevivía la copia vieja que llegara antes.
    // El ticker relacionado ancla la reescritura: sin él, la misma
    // historia NVDA/Iberdrola de dos agregadores no casaba.
    const ordered = [...items].sort((a, b) => (b.datetime ?? 0) - (a.datetime ?? 0));
    const unique = dedupeNewsEvents(ordered.map((item) => ({
        item,
        title: item.headline ?? '',
        url: item.url ?? undefined,
        summary: item.summary ?? null,
        source: item.source ?? null,
        ticker: item.related ?? null,
        date: item.datetime ? new Date(item.datetime * 1000).toISOString() : null,
        // Contrato de cobertura para que la copia absorbida declare
        // su atribución: la misma historia llega relacionada con el
        // socio del acuerdo (ASTS) y con el otro (T), y quedarse con
        // el `related` del representante la sacaba de la cola de la
        // empresa en cartera al seleccionar.
        coverage_count: 1,
        coverage: [] as Array<{ source: string | null; url: string | null; title: string | null; ticker: string | null }>,
    }))).map((row) => {
        const tickers = parseRelatedTickers([
            row.item.related ?? '',
            ...(row.coverage ?? []).map((entry) => entry.ticker ?? ''),
        ].join(','));
        return tickers.length > 0
            ? { ...row.item, related: tickers.join(',') }
            : row.item;
    });
    // Cronológico por la fecha del representante (el hecho), no por la
    // de la opinión/lista que lo republicó después.
    return unique.sort((a, b) => (b.datetime ?? 0) - (a.datetime ?? 0));
}

/**
 * Selección con jerarquía de cartera para Inicio/«Hoy»: deduplicar
 * ANTES de cortar (los duplicados ocupaban los huecos y la empresa
 * menos cubierta desaparecía) y repartir por símbolo en el orden
 * pedido (cartera antes que watchlist): primero el hecho más
 * reciente de cada símbolo (opinión/lista/analista no ocupan la
 * primera ronda), después el resto. Sin símbolos, misma jerarquía.
 * Género y rango material deciden QUÉ entra al cortar; lo devuelto
 * va cronológico descendente, que es el contrato de la superficie
 * (antes la selección devolvía su orden interno y un hecho duro
 * antiguo encabezaba sobre lo de hoy).
 */
export function selectNewsArticles<T extends {
    headline?: string | null;
    url?: string | null;
    summary?: string | null;
    source?: string | null;
    datetime?: number | null;
    related?: string | null;
}>(items: T[], symbols: string[] | undefined, maxArticles: number): T[] {
    const unique = dedupeArticles(items);
    const wanted = [...new Set((symbols ?? []).map((s) => s.trim().toUpperCase()).filter(Boolean))];
    // Jerarquía editorial antes que recencia al cortar: con 6 huecos,
    // la lista/opinión de hoy no deja fuera el hecho de ayer de la
    // misma empresa (ni el de otra en cartera). Dentro del género,
    // cronológico estricto.
    const byHierarchy = (a: T, b: T) =>
        newsGenreTier(a.headline) - newsGenreTier(b.headline)
        || newsMaterialityRank(b.headline) - newsMaterialityRank(a.headline)
        || (b.datetime ?? 0) - (a.datetime ?? 0);
    const byChronological = (a: T, b: T) => (b.datetime ?? 0) - (a.datetime ?? 0);
    if (wanted.length === 0 || maxArticles <= 0) {
        return [...unique].sort(byHierarchy).slice(0, Math.max(0, maxArticles)).sort(byChronological);
    }
    const queues = new Map<string, T[]>();
    const rest: T[] = [];
    for (const article of unique) {
        // `related` puede ser lista («AAPL,MSFT»): la historia pertenece a
        // la primera empresa pedida que aparezca en ella (orden de
        // cartera/watchlist), no a un símbolo inventado con la coma.
        const related = parseRelatedTickers(article.related);
        const owner = wanted.find((symbol) => related.some(
            (ticker) => symbol === ticker || tickerBase(symbol) === tickerBase(ticker),
        ));
        if (owner) queues.set(owner, [...(queues.get(owner) ?? []), article]);
        else rest.push(article);
    }
    // Dentro de cada símbolo manda el hecho sobre la opinión/lista
    // aunque sea anterior: la primera ronda reparte hechos, no
    // republicaciones. El resto general, misma jerarquía.
    for (const queue of queues.values()) queue.sort(byHierarchy);
    rest.sort(byHierarchy);
    const selected: T[] = [];
    // Rondas por símbolo: ninguna empresa con noticia queda fuera
    // porque otra (NVDA) llene la lista con sus últimas seis.
    for (let round = 0; selected.length < maxArticles; round++) {
        let added = false;
        for (const symbol of wanted) {
            const queue = queues.get(symbol) ?? [];
            if (round < queue.length && selected.length < maxArticles) {
                selected.push(queue[round]);
                added = true;
            }
        }
        if (!added) break;
    }
    for (const article of rest) {
        if (selected.length >= maxArticles) break;
        selected.push(article);
    }
    return selected.sort(byChronological);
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
