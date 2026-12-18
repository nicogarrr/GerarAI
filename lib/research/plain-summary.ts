import { isEvidenceGapParagraph, readingSections, type ReadingSection } from '@/lib/research/thesis-reading-sections';
import { isPlaceholderThesisText } from '@/lib/research/thesis-placeholder';
import { headerPriceOf } from '@/lib/research/analyst-upside';
import { quoteObservationLabel, type ExtendedQuote } from '@/lib/market/extended-quote';
import { formatPrice } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';

/**
 * Resumen llano de la ficha: las tres preguntas que un principiante hace
 * antes que ninguna cifra — qué hace la empresa, cómo gana dinero y qué
 * puede salir mal — respondidas con el texto ya escrito de la tesis
 * vigente (secciones narrativas o memo), nunca con texto inventado aquí.
 * Si la tesis no responde a una pregunta, esa respuesta es null y la
 * vista la omite: sin huecos «sin evidencia» ni relleno.
 *
 * «Qué hace» tiene que describir el negocio. Antes caía al resumen
 * ejecutivo cuando la sección de negocio venía combinada con «cómo gana»
 * («La empresa y cómo gana dinero» se consumía entera en la segunda
 * pregunta) y el resumen ejecutivo es veredicto/hipótesis, no negocio:
 * la primera pantalla respondía a «¿qué hace?» con una hipótesis sin
 * confirmar (re-test ASTS v77). Ahora cada pregunta se resuelve por
 * párrafo (una sección combinada puede dar dos respuestas con párrafos
 * distintos), el resumen ejecutivo solo vale si describe actividad y no
 * abre con veredicto, y si la tesis no describe el negocio se usa la
 * identidad ya existente de la empresa (nombre + clasificación
 * sector/industria del snapshot, sin LLM), declarando su origen. La
 * descripción vale también en forma nominal («Banco comercial…»,
 * «Biotecnológica en fase clínica…») y un párrafo que mezcla negocio e
 * hipótesis aporta solo sus frases de actividad: la hipótesis nunca se
 * pinta como negocio, en ningún tipo de empresa.
 */
export type PlainSummary = {
    what: string | null;
    how: string | null;
    risks: string | null;
    /** De dónde sale «qué hace»: texto de la tesis o identidad de la empresa. */
    whatSource: 'thesis' | 'identity' | null;
};

export type PlainSummaryThesis = {
    narrative_sections?: ReadingSection[] | null;
    thesis_markdown?: string | null;
    executive_summary?: string | null;
    hypothesis?: string | null;
    invalidation_criteria?: string[] | null;
};

const normalize = (text: string) =>
    text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim().toLowerCase();

// «Cómo gana» se busca antes que «qué hace»: «modelo de negocio» contiene
// «negocio» y caería en la primera pregunta si el orden fuera el inverso.
const HOW_TITLE = /como gana|modelo de negocio|ingresos|monetiz|how (it|the company) makes|revenue|business model/;
const RISKS_TITLE = /riesgo|risk|que puede salir mal|what could go wrong|invalid/;
const WHAT_TITLE = /que hace|negocio|actividad|descripcion|empresa|what (it|the company) does|business|company|overview/;
// Una sección combinada nombra expresamente la actividad y también los ingresos.
// «Modelo de negocio» solo no basta para usar su texto como descripción.
const COMBINED_WHAT_TITLE = /\b(?:que hace|actividad|descripcion|la empresa (?:y|&)|what (?:it|the company) does|company overview)\b/;
// Secciones que nunca responden a «qué hace»: son veredicto, no negocio.
const VERDICT_TITLE = /hipotesis|hypothesis|resumen ejecutivo|executive summary|valoracion|valuation|decision|veredicto|verdict/;
// Lenguaje de veredicto/hipótesis: un párrafo así no describe el negocio,
// aunque viva en una sección con título de negocio.
const VERDICT_TEXT = /hipotesis|sin confirmar|no confirmad|por confirmar|por demostrar|valor justo|valor intrinseco|precio objetivo|objetivo de precio|infravalor\w*|sobrevalor\w*|potencial( de (subida|revalorizacion))?|revalorizacion|margen de seguridad|escenario (base|alcista|bajista)|flujo de caja descontado|recomendamos|creemos que|nuestra tesis|la tesis es|el mercado (duda|no reconoce|descuenta|infravalor\w*)|descuento (frente|respecto|del|de un)|cotiza (a|con|por debajo|por encima|barat\w*|car\w*)|barat\w* frente a|car\w* frente a|multiplos (bajos|deprimidos|baratos|exigentes|altos)|frente a (sus )?comparables|oportunidad de (compra|inversion)|punto de entrada|precio de entrada|catalizador|rentabilidad esperada|tir esperada|sobreponderar|infraponderar|si (logra|consigue|completa|despliega|ejecuta)|podria (valer|duplicar|triplicar)|fair value|intrinsic value|price target|price objective|undervalued|overvalued|hypothesis|unconfirmed|margin of safety|upside|downside|trading at|cheap relative|expected return|entry point|catalyst|overweight|underweight|re-?rating|buy rating|sell rating/;
// Actividad de negocio en el propio párrafo (para secciones combinadas o
// con título libre del narrador, donde el título no clasifica).
// También formas nominales: muchas tesis describen sin verbo de actividad
// («Banco comercial que…», «Biotecnológica en fase clínica…», «Cadena de
// supermercados…», «Constelación de satélites en despliegue…») y exigir el
// verbo dejaba esas empresas con la identidad fina de sector/industria.
const BUSINESS_TEXT = /\b(fabrica|produce|opera|vende|ofrece|desarrolla|presta|gestiona|comercializa|distribuye|suministra|construye|alquila|asegura|transporta|extrae|refina|explota|cultiva|procesa|ensambla|disena|licencia|franquicia|intermedia|capta|concede|financia|invierte|investiga|patenta|genera|entrega|aloja|arrienda|adquiere|posee|manufactures|operates|sells|provides|develops|offers|manages|supplies|builds|leases|insures|designs|licenses|franchises|processes|extracts|transports|underwrites|lends|takes deposits)\b|compania de|empresa de|proveedor de|plataforma de|red de|banco (comercial|minorista|de inversion|universal)|entidad financiera|aseguradora|reaseguradora|farmaceutica|biotecnologica|laboratorio farmaceutico|cadena de (tiendas|supermercados|hoteles|restaurantes|farmacias)|supermercados de|minorista|mayorista|aerolinea|naviera|petrolera|gasista|inmobiliaria|promotora|constructora|fabricante de|productor de|operador de|constelacion de|gestora de|holding de|company that|provider of|platform for|retail bank|commercial bank|investment bank|insurer|pharmaceutical|biotech|retailer|supermarket chain|airline|manufacturer of|operator of|developer of|satellite constellation|clinical-stage|real estate company|construction company/;
const HOW_TEXT = /cobra|ingresos (por|de|proceden)|revenue (from|comes)|suscripcion|cuota mensual|comision|tarifa|clientes pagan|monetiz|charges|subscription|fees from/;
const RISKS_TEXT = /riesgo|risk|quema caja|burns cash|necesita financiar|depende de|deuda vence|si el despliegue|if deployment/;

/** Primeras frases legibles de un párrafo, con tope: llano es corto. */
function plainExcerpt(paragraph: string | null | undefined, max = 320): string | null {
    if (isPlaceholderThesisText(paragraph)) return null;
    if (paragraph && isEvidenceGapParagraph(paragraph)) return null;
    const text = (paragraph ?? '').replace(/\s+/g, ' ').trim();
    if (text.length < 40) return null;
    if (text.length <= max) return text;
    const cut = text.slice(0, max);
    const sentenceEnd = Math.max(cut.lastIndexOf('. '), cut.lastIndexOf('! '), cut.lastIndexOf('? '));
    if (sentenceEnd >= 120) return cut.slice(0, sentenceEnd + 1);
    const wordEnd = cut.lastIndexOf(' ');
    // Sin frontera de palabra no hay extracto legible: cortar a mitad de
    // token truncaría la palabra (o la cifra) y parecería otro dato.
    if (wordEnd <= 0) return null;
    // El corte tampoco deja la frase colgando de una preposición o un
    // artículo («cotiza a…»): se retira la palabra de enlace final.
    const excerpt = cut.slice(0, wordEnd).trimEnd()
        .replace(/[\s,;:]+$/, '')
        .replace(/\s+(?:a|al|con|de|del|en|frente a|hasta|para|por|que|y)$/i, '');
    return `${excerpt}…`;
}

/**
 * Extracto limpio para una pregunta: desde la primera frase que la responde
 * (cue) hasta antes de la primera frase de veredicto/hipótesis. Un párrafo
 * real mezcla a menudo negocio e hipótesis («Constelación en despliegue…
 * Hipótesis sin confirmar: el valor justo…»); rechazarlo entero dejaba la
 * identidad fina y aceptarlo entero pintaba la hipótesis como negocio.
 */
function cleanExcerpt(paragraph: string | null | undefined, cue: RegExp): string | null {
    if (isPlaceholderThesisText(paragraph)) return null;
    if (paragraph && isEvidenceGapParagraph(paragraph)) return null;
    const text = (paragraph ?? '').replace(/\s+/g, ' ').trim();
    if (text.length < 40) return null;
    const sentences = text.split(/(?<=[.!?])\s+/).filter(Boolean);
    const start = sentences.findIndex((sentence) => {
        const normalized = normalize(sentence);
        return cue.test(normalized) && !VERDICT_TEXT.test(normalized);
    });
    if (start < 0) return null;
    const kept: string[] = [];
    for (const sentence of sentences.slice(start, start + 3)) {
        if (VERDICT_TEXT.test(normalize(sentence))) break;
        kept.push(sentence);
    }
    return plainExcerpt(kept.join(' '));
}

type Candidate = { title: string; paragraph: string; excerpt: string };

function candidates(sections: ReadingSection[]): Candidate[] {
    const out: Candidate[] = [];
    for (const section of sections) {
        const title = normalize(section.titulo);
        if (VERDICT_TITLE.test(title)) continue;
        for (const paragraph of section.parrafos) {
            const excerpt = plainExcerpt(paragraph);
            if (excerpt) out.push({ title, paragraph, excerpt });
        }
    }
    return out;
}

function pick(
    pool: Candidate[],
    used: Set<Candidate>,
    title: RegExp,
    textCue: RegExp,
    gate: (candidate: Candidate) => boolean,
    excerptOf: (candidate: Candidate) => string | null = (candidate) => candidate.excerpt,
): string | null {
    const usable = pool.filter((c) => !used.has(c) && gate(c));
    // Título y contenido puntúan: en una sección combinada («La empresa y
    // cómo gana dinero») el primer párrafo lleva el título de las dos
    // preguntas, y solo el contenido dice cuál responde cada párrafo.
    let chosen: Candidate | undefined;
    let best = 0;
    for (const candidate of usable) {
        const score = (title.test(candidate.title) ? 1 : 0)
            + (textCue.test(normalize(candidate.paragraph)) ? 1 : 0);
        if (score > best) { best = score; chosen = candidate; }
    }
    if (!chosen) return null;
    used.add(chosen);
    return excerptOf(chosen);
}

/** Frases de actividad del texto, sin veredicto/hipótesis; null si no hay. */
function businessExcerpt(text: string | null | undefined): string | null {
    return cleanExcerpt(text, BUSINESS_TEXT);
}

export function plainSummary(
    thesis: PlainSummaryThesis | null | undefined,
    identityText?: string | null,
): PlainSummary {
    const identity = (identityText ?? '').replace(/\s+/g, ' ').trim();
    // La identidad es clasificación registrada, nunca una hipótesis que el
    // llamante haya pasado por error como descripción.
    const identityWhat = identity.length >= 8 && !isPlaceholderThesisText(identity)
        && !VERDICT_TEXT.test(normalize(identity)) ? identity : null;
    if (!thesis) {
        return { what: identityWhat, how: null, risks: null, whatSource: identityWhat ? 'identity' : null };
    }
    const pool = candidates(readingSections(thesis));
    const used = new Set<Candidate>();
    // «Cómo gana» vale por cue textual o por título de ingresos (una sección
    // «Ingresos» puede repartir por geografía sin decir «cobra»); en ambos
    // casos el extracto corta antes de la primera frase de veredicto.
    const howExcerpt = (c: Candidate) => cleanExcerpt(c.paragraph, HOW_TEXT)
        ?? (HOW_TITLE.test(c.title) && !COMBINED_WHAT_TITLE.test(c.title)
            ? cleanExcerpt(c.paragraph, /./)
            : null);
    const how = pick(pool, used, HOW_TITLE, HOW_TEXT, (c) =>
        howExcerpt(c) !== null
        && (!(HOW_TITLE.test(c.title) && COMBINED_WHAT_TITLE.test(c.title)) || HOW_TEXT.test(normalize(c.paragraph))),
        howExcerpt,
    );
    const risks = pick(pool, used, RISKS_TITLE, RISKS_TEXT, () => true)
        ?? plainExcerpt(thesis.invalidation_criteria?.find((criterion) => criterion.trim().length >= 40));
    // Un título de ingresos solo no describe la actividad. Si es combinado,
    // exige un párrafo de negocio distinto del de ingresos y sin veredicto.
    // Sin atajo por título: un párrafo de hipótesis dentro de una sección
    // «La empresa…» respondía a «qué hace» si su veredicto no estaba en la
    // lista corta. Describir actividad es obligatorio; si la tesis no lo
    // hace, manda la identidad, no la hipótesis.
    const whatFromThesis = pick(
        pool, used, WHAT_TITLE, BUSINESS_TEXT,
        (c) => {
            const excerpt = businessExcerpt(c.paragraph);
            if (!excerpt) return false;
            if (HOW_TITLE.test(c.title)) {
                return COMBINED_WHAT_TITLE.test(c.title) && !HOW_TEXT.test(normalize(excerpt));
            }
            return true;
        },
        (c) => businessExcerpt(c.paragraph),
    ) ?? businessExcerpt(thesis.executive_summary);
    const what = whatFromThesis ?? identityWhat;
    // La misma frase no responde a dos preguntas: si una respuesta coincide
    // con otra, se queda solo la primera en leerse.
    const seen = new Set<string>();
    const dedupe = (answer: string | null) => {
        if (!answer || seen.has(answer)) return null;
        seen.add(answer);
        return answer;
    };
    const dedupedWhat = dedupe(what);
    return {
        what: dedupedWhat,
        how: dedupe(how),
        risks: dedupe(risks),
        whatSource: dedupedWhat ? (whatFromThesis && dedupedWhat === whatFromThesis ? 'thesis' : 'identity') : null,
    };
}

/** ¿Merece panel propio? Con una sola respuesta sería repetir la tarjeta
 *  «Última tesis» que va justo debajo; con dos o más, orienta de verdad. */
export function plainSummaryWorthShowing(summary: PlainSummary): boolean {
    // Sin «qué hace» no hay panel: «cómo gana» + riesgos sin negocio era
    // justo la primera pantalla que no orientaba. Con negocio y una
    // respuesta más, orienta; solo negocio repetiría la cabecera.
    return Boolean(summary.what) && Boolean(summary.how || summary.risks);
}

export type PlainSummaryPrice = {
    /** Precio completo, sin compactar ni truncar (mismo formato que la cabecera). */
    priceText: string;
    /** Sesión y fecha/hora de esa cotización, con la etiqueta de la cabecera. */
    observation: string;
};

/**
 * Precio vigente del panel «En llano»: la MISMA cotización canónica de la
 * cabecera (la que alimenta Vistazo, el PER canónico y el potencial de
 * analistas), nunca una cifra citada en la prosa de la tesis, que es la
 * instantánea de cuando se escribió y queda desfasada frente a la cabecera
 * y la valoración. Solo se pinta si es utilizable como precio de hoy
 * (`headerPriceOf`: sesión vigente, divisa válida) Y viene fechada
 * (`quoteObservationLabel`: sesión + día y hora); sin fecha no hay línea,
 * porque un precio sin fechar junto a la prosa vieja no aclara cuál manda.
 */
export function plainSummaryPrice(
    quote: ExtendedQuote | null | undefined,
    locale: Locale = DEFAULT_LOCALE,
    nowMs: number = Date.now(),
): PlainSummaryPrice | null {
    const header = headerPriceOf(quote, nowMs);
    if (!header) return null;
    const observation = quoteObservationLabel(quote ?? null, locale);
    if (!observation) return null;
    return {
        priceText: formatPrice(header.price, header.currency, {}, undefined, locale),
        observation,
    };
}
