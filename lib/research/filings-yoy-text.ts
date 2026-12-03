/**
 * Informe frente al año anterior (filing_yoy_service.py y filing_changes.py):
 * el backend manda en castellano los motivos de «sin datos», la etiqueta del
 * análisis de texto y los nombres de sección. En inglés se traducen; en
 * castellano, y con un texto que no se reconoce, pasa el del backend tal cual.
 */
import type { Locale } from '@/lib/i18n/locale';

const FILINGS_YOY_EN: Record<string, string> = {
  'Sin informe comparable del mismo periodo del año anterior.': 'No comparable report for the same period of the prior year.',
  'Análisis de texto aún no generado para este informe.': 'Text analysis not generated yet for this report.',
  'Sin texto identificable en uno o ambos informes.': 'No identifiable text in one or both reports.',
  'Sección demasiado extensa para la comparación acotada.': 'Section too long for the bounded comparison.',
  'Comparación textual, no materialidad financiera': 'Text comparison, not financial materiality',
  'Factores de riesgo': 'Risk factors',
  'Perspectivas y guidance': 'Outlook and guidance',
  'Partes relacionadas': 'Related parties',
};

// f"Sin {form} oficial de la SEC guardado para esta empresa." (+ causa opcional)
const NO_FORM = /^Sin (\S+) oficial de la SEC guardado para esta empresa\./;
// filing_yoy_service.py: SEC_DOWNLOAD_UNAVAILABLE (si cambia alli, cambiar aqui).
const NO_FORM_SEC_CAUSE =
  ' Este despliegue obtiene el texto de los filings de sec.gov y esa descarga no siempre esta disponible (p. ej., si la SEC bloquea el acceso), asi que el documento oficial puede no haberse guardado aun.';
const NO_FORM_SEC_CAUSE_EN =
  ' This deployment obtains filing text from sec.gov and that download is not always available (e.g. if the SEC blocks access), so the official document may not have been stored yet.';

export function filingsYoyText<T extends string | null | undefined>(text: T, locale: Locale): T | string {
  if (locale !== 'en' || !text) return text;
  if (Object.hasOwn(FILINGS_YOY_EN, text)) return FILINGS_YOY_EN[text];
  const form = NO_FORM.exec(text);
  if (!form) return text;
  const base = `No official SEC ${form[1]} stored for this company.`;
  if (text === form[0]) return base;
  if (text === form[0] + NO_FORM_SEC_CAUSE) return base + NO_FORM_SEC_CAUSE_EN;
  return text;
}
