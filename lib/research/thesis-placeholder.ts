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
  /^(?:tesis\s+(?:de\s+\S+\s+)?no\s+publicable\s+todav[ií]a|tesis\s+provisional\s+de\b|sin\s+hip[oó]tesis\s+comprobable\s+todav[ií]a|hip[oó]tesis\s+en\s+formaci[oó]n\b|hip[oó]tesis\s+(?:a[uú]n\s+)?sin\s+confirmar\b|hip[oó]tesis\s+no\s+confirmada\b|sin\s+confirmar\s*:|por\s+confirmar\s*:|unconfirmed\s+hypothesis\b|pendiente\s*:|sin\s+datos\s+(?:suficientes|disponibles|verificables)\b|contenido\s+(?:de\s+)?plantilla\b|texto\s+de\s+plantilla\b|lorem\s+ipsum\b|unpublished\s+draft\b|no\s+publishable\s+thesis\b|placeholder\b)/i;

const EVIDENCE_GAP_OPENING = /^(?:sin\s+evidencia|no\s+hay\s+evidencia)\b/i;

const PLACEHOLDER_MARKER =
  /\{\{\s*[^}]+\}\}|\{(?:ticker|empresa|company|nombre|name)\}|\[[^\]]*(?:placeholder|pendiente|por\s+completar|todo|xxx)\b[^\]]*\]/i;

export function isPlaceholderThesisText(text: string | null | undefined): boolean {
  const trimmed = (text ?? '').trim();
  if (!trimmed) return false;
  if (PLACEHOLDER_MARKER.test(trimmed)) return true;
  // Con enlace a fuente el párrafo afirma algo comprobable: no es plantilla.
  if (/https?:\/\//.test(trimmed)) return false;
  // Una salvedad puede abrir un párrafo que también afirma algo sobre el
  // negocio. La regla editorial distingue el hueco aislado de una cláusula
  // u oración que sigue, sin alterar los marcadores inequívocos de plantilla.
  if (EVIDENCE_GAP_OPENING.test(trimmed)) return isEvidenceGapParagraph(trimmed.replace(/\s+/g, ' '));
  return PLACEHOLDER_OPENING.test(trimmed);
}
