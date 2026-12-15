import { readingSections, type ReadingSection } from '@/lib/research/thesis-reading-sections';

/**
 * Resumen llano de la ficha: las tres preguntas que un principiante hace
 * antes que ninguna cifra — qué hace la empresa, cómo gana dinero y qué
 * puede salir mal — respondidas con el texto ya escrito de la tesis
 * vigente (secciones narrativas o memo), nunca con texto inventado aquí.
 * Si la tesis no responde a una pregunta, esa respuesta es null y la
 * vista la omite: sin huecos «sin evidencia» ni relleno.
 */
export type PlainSummary = {
    what: string | null;
    how: string | null;
    risks: string | null;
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
const WHAT_TITLE = /que hace|negocio|actividad|descripcion|what (it|the company) does|business|company|overview/;

/** Primeras frases legibles de un párrafo, con tope: llano es corto. */
function plainExcerpt(paragraph: string | null | undefined, max = 320): string | null {
    const text = (paragraph ?? '').replace(/\s+/g, ' ').trim();
    if (text.length < 40) return null;
    if (text.length <= max) return text;
    const cut = text.slice(0, max);
    const sentenceEnd = Math.max(cut.lastIndexOf('. '), cut.lastIndexOf('! '), cut.lastIndexOf('? '));
    if (sentenceEnd >= 120) return cut.slice(0, sentenceEnd + 1);
    const wordEnd = cut.lastIndexOf(' ');
    return `${cut.slice(0, wordEnd > 0 ? wordEnd : max).trimEnd()}…`;
}

function answerFrom(sections: ReadingSection[], title: RegExp, used: Set<ReadingSection>): string | null {
    for (const section of sections) {
        if (used.has(section) || !title.test(normalize(section.titulo))) continue;
        const answer = plainExcerpt(section.parrafos.find((paragraph) => paragraph.trim().length >= 40));
        if (answer) {
            used.add(section);
            return answer;
        }
    }
    return null;
}

export function plainSummary(thesis: PlainSummaryThesis | null | undefined): PlainSummary {
    if (!thesis) return { what: null, how: null, risks: null };
    const sections = readingSections(thesis);
    const used = new Set<ReadingSection>();
    const how = answerFrom(sections, HOW_TITLE, used);
    const risks = answerFrom(sections, RISKS_TITLE, used)
        ?? plainExcerpt(thesis.invalidation_criteria?.find((criterion) => criterion.trim().length >= 40));
    const what = answerFrom(sections, WHAT_TITLE, used)
        ?? plainExcerpt(thesis.executive_summary);
    // La misma frase no responde a dos preguntas: si el resumen ejecutivo
    // coincide con otra respuesta, se queda solo la primera en leerse.
    const seen = new Set<string>();
    const dedupe = (answer: string | null) => {
        if (!answer || seen.has(answer)) return null;
        seen.add(answer);
        return answer;
    };
    return { what: dedupe(what), how: dedupe(how), risks: dedupe(risks) };
}

/** ¿Merece panel propio? Con una sola respuesta sería repetir la tarjeta
 *  «Última tesis» que va justo debajo; con dos o más, orienta de verdad. */
export function plainSummaryWorthShowing(summary: PlainSummary): boolean {
    return [summary.what, summary.how, summary.risks].filter(Boolean).length >= 2;
}
