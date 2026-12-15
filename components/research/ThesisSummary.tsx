import { formatGeneratedDate } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { cleanThesisText } from '@/lib/research/thesis-text';
import { thesisIsPublic } from '@/lib/research/thesis-publication';
import { isCashBurn } from '@/lib/research/cash-burn';
import { modelIsPublishable } from '@/lib/research/coverage-state';
import { LeanSealBadge } from '@/components/research/LeanSealBadge';

export type ThesisTextVersion = {
  status: string; version: number; created_at?: string | null; executive_summary?: string | null; shared?: boolean;
  /** Sello Lean opcional del backend (solo si la prueba compiló); ausente = sin insignia. */
  lean_seal?: unknown;
};

/** Publication alone does not establish that persisted valuation prose is usable.
 * Uses the shared published-only rule, matching the research page. */
export function canShowThesisText(thesis: ThesisTextVersion, model: { publishable: boolean; status?: string | null } | null | undefined): boolean {
  // Quema de caja: el resumen ES el veredicto del motor (dato reportado, sin cifras de valoración),
  // así que no depende de que el modelo sea publicable ni de que la tesis esté publicada.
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
  // («auditada, pendiente de publicación») para no esconder el análisis; un
  // modelo explícitamente no publicable sigue reteniéndola.
  if (thesis.status === 'final') return model == null || modelIsPublishable(model);
  return false;
}

export function WithheldThesisText({ thesis, model, locale = DEFAULT_LOCALE }: { thesis: ThesisTextVersion; model: { publishable: boolean; status?: string | null } | null | undefined; locale?: Locale }) {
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

export function ThesisSummary({ thesis, model, locale = DEFAULT_LOCALE }: { thesis: ThesisTextVersion; model: { publishable: boolean; status?: string | null } | null | undefined; locale?: Locale }) {
  if (!canShowThesisText(thesis, model)) return <WithheldThesisText thesis={thesis} model={model} locale={locale} />;
  return <>
    <p className="mt-3 line-clamp-3 text-sm leading-6 text-gray-300 md:line-clamp-none">{cleanThesisText(thesis.executive_summary)}</p>
    <LeanSealBadge thesis={thesis} locale={locale} />
  </>;
}
