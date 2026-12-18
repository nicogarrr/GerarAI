import { isEvidenceGapParagraph } from '@/lib/research/thesis-reading-sections';

/**
 * Contenido plantilla de una tesis: el texto de hueco que el motor persiste
 * cuando aún no hay análisis (resumen «no publicable todavía», hipótesis
 * «sin hipótesis comprobable», secciones «Pendiente:…» o marcadores entre
 * corchetes). Presentarlo como cuerpo de la tesis lo hace pasar por
 * análisis real (re-test ASTS, 18-dic-2026); las superficies lo sustituyen
 * por una línea de estado honesta. Vale para cualquier ticker y estado:
 * también una versión publicada con solo plantilla no se pinta como real.
 *
 * Solo se marca el texto cuyo contenido ES el hueco: la frase plantilla
 * abre el párrafo. Una tesis real que mencione «sin evidencia» a mitad de
 * una afirmación, o cite una fuente, no se toca.
 */
const PLACEHOLDER_OPENING =
  /^(?:tesis\s+(?:de\s+\S+\s+)?no\s+publicable\s+todav[ií]a|tesis\s+provisional\b|versi[oó]n\s+provisional\b|borrador\s*(?:de\s+tesis)?\s*:|an[aá]lisis\s+pendiente\b|no\s+se\s+puede\s+valorar\s+todav[ií]a\b|sin\s+hip[oó]tesis\s+comprobable\s+todav[ií]a|hip[oó]tesis\s+en\s+formaci[oó]n\b|hip[oó]tesis\s+(?:a[uú]n\s+)?sin\s+confirmar\b|hip[oó]tesis\s+no\s+confirmada\b|sin\s+confirmar\s*:|por\s+confirmar\s*:|unconfirmed\s+hypothesis\b|pendiente\s*:|sin\s+datos\s+(?:suficientes|disponibles|verificables)\b|contenido\s+(?:de\s+)?plantilla\b|texto\s+de\s+plantilla\b|lorem\s+ipsum\b|unpublished\s+draft\b|draft\s+thesis\b|thesis\s+draft\b|this\s+thesis\s+is\s+not\s+(?:yet\s+)?publishable\b|no\s+publishable\s+thesis\b|placeholder\b|valoraci[oó]n\s+no\s+disponible\b|valuation\s+not\s+available\b|el\s+modelo\s+no\s+es\s+publicable\b|no\s+hay\s+un\s+modelo\s+publicable\s+verificado\b|the\s+model\s+is\s+not\s+publishable\b|there\s+is\s+no\s+verified\s+publishable\s+model\b)/i;

// «Sin evidencia…» no va en la apertura inequívoca: una salvedad puede
// abrir un párrafo que también afirma algo sobre el negocio, y esa
// distinción la hace isEvidenceGapParagraph (enlace incluido).
const EVIDENCE_GAP_OPENING = /^(?:sin\s+evidencia|no\s+hay\s+evidencia)\b/i;

// El motor persiste el hueco también como markdown («**Pendiente:** …»,
// «- Pendiente: …», «> Tesis provisional…»): el prefijo no convierte la
// plantilla en análisis.
const MARKDOWN_PREFIX = /^(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s*|\*\*|__|\*|_|`)+/;

const PLACEHOLDER_MARKER =
  /\{\{\s*[^}]+\}\}|\{(?:ticker|empresa|company|nombre|name)\}|\[[^\]]*(?:placeholder|pendiente|por\s+completar|todo|xxx)\b[^\]]*\]/i;

export function isPlaceholderThesisText(text: string | null | undefined): boolean {
  const trimmed = (text ?? '').trim().replace(MARKDOWN_PREFIX, '').trim();
  if (!trimmed) return false;
  if (PLACEHOLDER_MARKER.test(trimmed)) return true;
  // La salvedad de evidencia se juzga con su regla editorial (hueco
  // aislado frente a cláusula u oración que sigue; un enlace a fuente
  // la exime dentro de isEvidenceGapParagraph).
  if (EVIDENCE_GAP_OPENING.test(trimmed)) return isEvidenceGapParagraph(trimmed.replace(/\s+/g, ' '));
  // Un enlace no rescata una apertura plantilla inequívoca («Pendiente:
  // completar con https://…» sigue siendo hueco); el texto real que cita
  // una fuente no abre con estas frases y no se toca.
  return PLACEHOLDER_OPENING.test(trimmed);
}
