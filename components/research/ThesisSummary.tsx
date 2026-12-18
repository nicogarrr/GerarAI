import { formatGeneratedDate } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { cleanThesisText } from '@/lib/research/thesis-text';
import { thesisIsPublic } from '@/lib/research/thesis-publication';
import { isCashBurn } from '@/lib/research/cash-burn';
import { modelIsPublishable } from '@/lib/research/coverage-state';
import { LeanSealBadge } from '@/components/research/LeanSealBadge';
import { isPlaceholderThesisText } from '@/lib/research/thesis-placeholder';

export type ThesisTextVersion = {
  status: string; version: number; created_at?: string | null; executive_summary?: string | null; shared?: boolean;
  /** Sello Lean opcional del backend (solo si la prueba compiló); ausente = sin insignia. */
  lean_seal?: unknown;
};

type ThesisModel = { publishable: boolean; status?: string | null } | null | undefined;

/**
 * Cifras de valoración (escenarios, valor esperado, tarjeta de decisión):
 * solo con la puerta publicable completa. Un borrador nunca las sostiene,
 * aunque su texto sí se pueda leer (ver canShowThesisText).
 */
export function canShowThesisFigures(thesis: ThesisTextVersion, model: ThesisModel): boolean {
  if (isCashBurn(thesis.status)) return true;
  if (thesisIsPublic(thesis.status)) {
    // Una tesis publicada por otro tenant ya pasó la puerta con SU modelo; el
    // workspace actual no tiene por qué conservar una copia. Solo se retiene
    // si un modelo presente dice explícitamente que no es publicable.
    if (thesis.shared === true) return model == null || modelIsPublishable(model);
    // Publicada local: sigue exigiendo el modelo publicable (fail-closed).
    return modelIsPublishable(model);
  }
  // `final` ya pasó la auditoría de generación. Se muestra con marca de agua
  // («auditada, pendiente de publicación»); un modelo explícitamente no
  // publicable sigue reteniendo sus cifras.
  if (thesis.status === 'final') return model == null || modelIsPublishable(model);
  return false;
}

/**
 * Borrador legible: útil para revisar, sin publicar nada automáticamente.
 * Incluye `approved` (aprobada pero aún no publicada) y
 * `draft_failed_audit` (borrador que no pasó la auditoría de generación):
 * ambos escondían el cuerpo entero en la ficha (FICHA-02), justo los
 * estados en los que hay que leerla para decidir. Sus cifras siguen tras
 * canShowThesisFigures.
 */
const READABLE_DRAFT_STATUSES = new Set([
  'draft', 'review', 'changes_requested', 'insufficient_data',
  'approved', 'draft_failed_audit',
]);

export function isReadableDraftThesis(thesis: ThesisTextVersion): boolean {
  return READABLE_DRAFT_STATUSES.has((thesis.status ?? '').trim().toLowerCase());
}

/**
 * Texto de la tesis. La puerta del backend ya retiene el payload archivado
 * o con entradas inferidas (sustituye el resumen por el aviso de archivo);
 * esconder también el borrador vigente dejaba tesis como la v75 de ASTS
 * invisibles e inútiles sin decir qué hacer. El borrador se lee con su
 * aviso llano delante; sus cifras siguen tras canShowThesisFigures y no
 * se publica nada solo: publicar exige revisión humana.
 */
export function canShowThesisText(thesis: ThesisTextVersion, model: ThesisModel): boolean {
  if (canShowThesisFigures(thesis, model)) return true;
  return isReadableDraftThesis(thesis);
}

export function WithheldThesisText({ thesis, model, locale = DEFAULT_LOCALE }: { thesis: ThesisTextVersion; model: ThesisModel; locale?: Locale }) {
  const t = createTranslator(locale);
  const generated = formatGeneratedDate(thesis.created_at, undefined, locale);
  const reason = !thesisIsPublic(thesis.status)
    ? t('research.thesisWithheld.reasonNotPublic')
    : model?.publishable === false
      ? t('research.thesisWithheld.reasonNotPublishable')
      : t('research.thesisWithheld.reasonUnverified');
  return <p role="note" className="mt-3 rounded-lg border border-gray-700/60 bg-gray-800/20 p-3 text-sm leading-6 text-gray-300">
    {generated
      ? t('research.thesisWithheld.dated', { version: thesis.version, date: generated, reason })
      : t('research.thesisWithheld.undated', { version: thesis.version, reason })}
  </p>;
}

export function ThesisSummary({ thesis, model, locale = DEFAULT_LOCALE }: { thesis: ThesisTextVersion; model: ThesisModel; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!canShowThesisText(thesis, model)) return <WithheldThesisText thesis={thesis} model={model} locale={locale} />;
  // Contenido plantilla (resumen de hueco del motor) no es una tesis: una
  // línea de estado honesta en vez del placeholder presentado como análisis.
  if (isPlaceholderThesisText(thesis.executive_summary)) {
    return <p role="note" className="mt-3 text-sm leading-6 text-gray-400">
      {t('research.thesisWithheld.placeholderState', { version: thesis.version })}
    </p>;
  }
  const draft = isReadableDraftThesis(thesis) && !canShowThesisFigures(thesis, model);
  return <>
    {draft ? (
      <p role="note" className="mt-3 rounded-lg border border-gray-700/60 bg-surface-1 p-3 text-sm leading-6 text-gray-200">
        {t('research.thesisWithheld.draftPlain', { version: thesis.version })}
      </p>
    ) : null}
    <p className="mt-3 line-clamp-3 text-sm leading-6 text-gray-300 md:line-clamp-none">{cleanThesisText(thesis.executive_summary)}</p>
    <LeanSealBadge thesis={thesis} locale={locale} />
  </>;
}
