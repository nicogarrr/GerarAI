'use server';

import type { BrainPageContext } from '@/lib/brain/page-context';
import { syncedThesisId } from '@/lib/knowledge/document-reference';
import type { LibraryAnalysis } from '@/lib/knowledge/analysis';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { isNextRedirectError, ValidationError } from '@/lib/types/errors';

export type LibraryAnswer = {
  status: 'ok' | 'fragmentos' | 'sin_datos';
  kind: 'doctrina';
  mode?: 'respuesta' | 'analisis';
  analysis?: LibraryAnalysis;
  retrieval: string;
  message: string | null;
  answers: {
    text: string | null;
    citation: {
      chunk_id: number; document_id: number; thesis_version_id?: number; title: string; author: string | null;
      page_number: number | null; chunk_index: number; quote: string;
      source_url: string | null; publication_date: string | null; document_type: string;
    };
  }[];
};

export async function askKnowledge(question: string, scope: 'letters' | 'library', author?: string, mode: 'respuesta' | 'analisis' = 'respuesta', page?: BrainPageContext | null, documentId?: number, ticker?: string, thesisVersionId?: number): Promise<LibraryAnswer> {
  const trimmed = question.trim();
  if (trimmed.length < 3 || trimmed.length > 1200) throw new ValidationError('Escribe una pregunta de 3 a 1200 caracteres.', 'question');
  // Re-read the scoped metadata on send: the approval may have changed while the panel was open.
  // Never broaden a stale selection to the newest document, ticker, or full library.
  if (documentId !== undefined && (!Number.isSafeInteger(documentId) || documentId <= 0)) {
    throw new ValidationError('Documento no disponible.', 'documentId');
  }
  if (thesisVersionId !== undefined) {
    const { getKnowledgeDocument } = await import('@/lib/actions/research-tools.actions');
    const doc = documentId && scope === 'library' ? await getKnowledgeDocument(documentId) : null;
    if (!doc || doc.id !== documentId || syncedThesisId(doc) !== thesisVersionId || !thesisVersionId) {
      return { status: 'sin_datos', kind: 'doctrina', mode, retrieval: 'solo_texto', answers: [],
        message: 'No hay fragmentos de la biblioteca para esta pregunta.' };
    }
  }
  // POST LLM: presupuesto explícito, no el GET rápido. Sin catch: conserva errores API/sesión.
  return researchRequest<LibraryAnswer>('/api/knowledge/chat', {
    method: 'POST', timeoutMs: mode === 'analisis' ? 90_000 : 60_000,
    body: jsonBody({ question: trimmed, scope, author: author || null, mode, page: page ?? null, ...(Number.isSafeInteger(documentId) && documentId! > 0 ? { document_id: documentId } : {}), ...(ticker?.trim() ? { ticker: ticker.trim() } : {}) }),
  });
}

export type AskKnowledgeResult =
  | { ok: true; answer: LibraryAnswer }
  | { ok: false; cause: 'validation'; message: string };

/**
 * La validacion de la pregunta vuelve como RESULTADO, no como throw: en
 * produccion Next enmascara el error lanzado (mensaje generico + digest) y
 * el panel mostraba «No se pudo consultar la biblioteca» para una pregunta
 * de 2 caracteres. El cliente comprueba longitud 3..1200, pero no tope:
 * una pregunta larga lo alcanza de verdad. Contrato del carril B
 * (createAlertResult): mensaje de negocio serializable; motor caido, sesion
 * y redirects siguen lanzando.
 */
export async function askKnowledgeResult(
  question: string,
  scope: 'letters' | 'library',
  author?: string,
  mode: 'respuesta' | 'analisis' = 'respuesta',
  page?: BrainPageContext | null,
  documentId?: number,
  ticker?: string,
  thesisVersionId?: number,
): Promise<AskKnowledgeResult> {
  try {
    return { ok: true, answer: await askKnowledge(question, scope, author, mode, page, documentId, ticker, thesisVersionId) };
  } catch (error) {
    if (isNextRedirectError(error)) throw error;
    if (error instanceof ValidationError) {
      return { ok: false, cause: 'validation', message: error.message };
    }
    throw error;
  }
}
