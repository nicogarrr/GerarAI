import type { LibraryAnswer } from '@/lib/actions/knowledge-chat.actions';
import { analysisLabels, analysisToText } from '@/lib/knowledge/analysis';
import type { TranslationKey } from '@/lib/i18n/t';
import type { TranslateFn } from '@/lib/i18n/translate';
import { translateMessage } from '@/lib/i18n/translate';

/**
 * Avisos de la biblioteca (knowledge_chat.py `message` y knowledge_analysis.py
 * `aviso` y `probabilidades`): el backend los manda solo en castellano. El catálogo en castellano
 * guarda la misma frase; si coincide, se muestra la clave en el idioma activo.
 * Un texto distinto pasa tal cual.
 */
const LIBRARY_TEXT_KEYS: readonly TranslationKey[] = [
  'brain.library.messages.analysisUnavailable',
  'brain.library.messages.synthesisUnavailable',
  'brain.library.messages.notAnswered',
  'brain.library.messages.modelNotApproved',
  'brain.library.messages.citationsRejected',
  'brain.library.messages.providerDown',
  'brain.library.messages.noFragments',
  'brain.library.disclaimer',
  'brain.library.probabilityNote',
];

export function libraryText(text: string, t: TranslateFn): string {
  const key = LIBRARY_TEXT_KEYS.find((k) => translateMessage('es', k) === text);
  return key ? t(key) : text;
}

/** The visible answer and its plain-text copy share the same notice and fallback. */
export function libraryNotice(message: string | null | undefined, t: TranslateFn): string | null {
  const trimmed = message?.trim();
  return trimmed ? libraryText(trimmed, t) : null;
}

export function libraryEmptyCopy(status: LibraryAnswer['status'], t: TranslateFn): string {
  return status === 'sin_datos' ? t('brain.library.noData') : t('brain.panel.noLibraryData');
}

export function libraryAnswerToText(answer: LibraryAnswer, t: TranslateFn): string {
  const notice = libraryNotice(answer.message, t);
  const content = answer.analysis ? analysisToText({
    ...answer.analysis,
    probabilidades: libraryText(answer.analysis.probabilidades, t),
    aviso: libraryText(answer.analysis.aviso, t),
  }, analysisLabels(t)) : (answer.answers ?? []).map(({ text, citation }) => {
    const source = [citation.author?.trim() || t('brain.library.unregisteredAuthor'), citation.title];
    if (citation.page_number !== null) source.push(t('brain.library.pageN', { n: citation.page_number }));
    if (citation.chunk_index !== null) source.push(t('brain.library.chunkN', { n: citation.chunk_index + 1 }));
    if (citation.publication_date) source.push(citation.publication_date);
    return [text, `«${citation.quote}» (${source.join(' · ')})`].filter(Boolean).join('\n');
  }).join('\n\n');
  return [notice, content].filter(Boolean).join('\n\n') || libraryEmptyCopy(answer.status, t);
}
