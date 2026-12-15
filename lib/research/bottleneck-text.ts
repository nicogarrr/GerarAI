/**
 * Cuellos de botella (routes/bottlenecks.py y bottleneck_discovery_service.py):
 * el backend manda en castellano el método, la limitación, la nota de los
 * candidatos, la etiqueta «INFERIDO» y la hipótesis de cada candidato (una
 * plantilla con listas cerradas). En inglés se traducen; en castellano, y con
 * un texto que no se reconoce, pasa el del backend tal cual.
 */
import { naFor } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';

const FIXED_EN: Record<string, string> = {
  'Extracción determinista de documentos y titulares almacenados': 'Deterministic extraction from stored documents and headlines',
  'Se requieren al menos dos autores o editores independientes; no implica una recomendación de inversión':
    'At least two independent authors or publishers are required; this is not an investment recommendation',
  'Candidatos INFERIDOS por un modelo a partir de evidencias almacenadas; son hipótesis, no hechos ni recomendaciones. Las URLs proceden de la fuente guardada, nunca del modelo':
    'Candidates INFERRED by a model from stored evidence; they are hypotheses, not facts or recommendations. URLs come from the stored source, never from the model',
  INFERIDO: 'INFERRED',
};

const EXPOSURES_EN: Record<string, string> = { beneficiada: 'helped', afectada: 'hurt' };

const CHANNELS_EN: Record<string, string> = {
  'suministra de forma directa el recurso o componente escaso': 'it directly supplies the scarce resource or component',
  'controla capacidad productiva en el segmento afectado': 'it controls production capacity in the affected segment',
  'depende del recurso escaso para producir o entregar': 'it depends on the scarce resource to produce or deliver',
  'opera infraestructura o logística ligada al cuello de botella': 'it runs infrastructure or logistics tied to the bottleneck',
  'ofrece una alternativa al recurso escaso': 'it offers an alternative to the scarce resource',
};

const UNIDENTIFIED_ES = 'Una empresa aún sin identificar (N/D)';
const UNIDENTIFIED_EN = `A company not yet identified (${naFor('en')})`;

const REASONING =
  /^Hipótesis del modelo, no un hecho: (.+) podría resultar (\S+) por este cuello de botella porque (.+)\. Se infiere de las evidencias citadas\.$/;

/** Nombre interno de modelo nunca visible: se retira cualquier
 *  «modelo/model: <id>» o id tipo gpt-…/claude-… que el backend cuele. */
function stripModelName(text: string): string {
  return text
    .replace(/\b(?:modelo|model)\s*[:=]\s*\S+/gi, 'modelo')
    .replace(/\b(?:gpt|claude|gemini|llama|qwen|deepseek|mistral)[\w.-]*/gi, 'modelo')
    .replace(/del modelo/g, 'inferida')
    .replace(/por un modelo/g, 'a partir de las evidencias')
    .replace(/nunca del modelo/g, 'nunca de la inferencia');
}

/** Hipótesis guardadas antes de acentuar la plantilla («Hipotesis… podria…
 *  logistica»): se corrigen las palabras cerradas de la plantilla al pintar,
 *  sin tocar títulos de evidencia ni texto libre. */
const ACCENT_FIXES: Record<string, string> = {
  Hipotesis: 'Hipótesis',
  hipotesis: 'hipótesis',
  podria: 'podría',
  logistica: 'logística',
  senal: 'señal',
  senales: 'señales',
  ultima: 'última',
  Extraccion: 'Extracción',
  recomendacion: 'recomendación',
  inversion: 'inversión',
};

function fixAccents(text: string): string {
  return text.replace(/\b(Hipotesis|hipotesis|podria|logistica|senales|senal|ultima|Extraccion|recomendacion|inversion)\b/g,
    (word) => ACCENT_FIXES[word] ?? word);
}

export function bottleneckText<T extends string | null | undefined>(text: T, locale: Locale): T | string {
  if (!text) return text;
  if (locale !== 'en') return fixAccents(stripModelName(text));
  return Object.hasOwn(FIXED_EN, text) ? FIXED_EN[text] : stripModelName(text);
}

/** La hipótesis de un candidato; si no encaja con la plantilla actual, pasa tal cual. */
export function bottleneckReasoningText(text: string, locale: Locale): string {
  if (!text) return text;
  if (locale !== 'en') return fixAccents(stripModelName(text));
  const match = REASONING.exec(fixAccents(text.trim()));
  if (!match) return text;
  const [, who, exposure, channel] = match;
  if (!Object.hasOwn(EXPOSURES_EN, exposure) || !Object.hasOwn(CHANNELS_EN, channel)) return text;
  const subject = who === UNIDENTIFIED_ES ? UNIDENTIFIED_EN : who;
  return `Inferred hypothesis, not a fact: ${subject} could be ${EXPOSURES_EN[exposure]} by this bottleneck because ${CHANNELS_EN[channel]}. Inferred from the cited evidence.`;
}
