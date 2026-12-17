'use client';
import Link from 'next/link';

import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

import { markdownComponents } from '@/components/research/MarkdownComponents';
import { type LibraryAnswer } from '@/lib/actions/knowledge-chat.actions';
import { type CitedPoint } from '@/lib/knowledge/analysis';
import { useFormat, useT } from '@/lib/i18n/client';
import { libraryEmptyCopy, libraryNotice, libraryText } from '@/lib/knowledge/library-text';

type Citation = LibraryAnswer['answers'][number]['citation'];

function citationLine(t: ReturnType<typeof useT>, cite: Citation) {
  // Un autor vacío o solo espacios es una fuente sin autor declarado: se dice,
  // nunca se pinta un hueco con el separador colgado (" · Carta 1984 · ...").
  const parts = [cite.author?.trim() || t('brain.library.unregisteredAuthor'), cite.title];
  if (cite.page_number !== null) parts.push(t('brain.library.pageN', { n: cite.page_number }));
  if (cite.chunk_index !== null) parts.push(t('brain.library.chunkN', { n: cite.chunk_index + 1 }));
  if (cite.publication_date) parts.push(cite.publication_date);
  return parts.join(' · ');
}

function links(t: ReturnType<typeof useT>, cite: Citation) {
  let reader: string | null = null;
  if (cite.source_kind !== 'knowledge_rag_v2') {
    const version = Number.isSafeInteger(cite.thesis_version_id) && cite.thesis_version_id! > 0 ? `&thesis=${cite.thesis_version_id}` : '';
    reader = cite.document_type === 'fund_letter' ? `/inversores/cartas/${cite.document_id}?pagina=${Math.floor(cite.chunk_index / 8) + 1}#chunk-${cite.chunk_id}` : `/knowledge?document=${cite.document_id}${version}&chunk=${cite.chunk_id}&index=${cite.chunk_index}#chunk-${cite.chunk_id}`;
  }
  const original = cite.source_url && /^https?:\/\//i.test(cite.source_url) ? `${cite.source_url}${cite.source_url.includes('#') || cite.page_number === null ? '' : `#page=${cite.page_number}`}` : null;
  if (!reader && !original) return null;
  return <div className="mt-2 flex flex-wrap gap-4 text-sm text-teal-300 [&>a]:inline-flex [&>a]:min-h-11 [&>a]:items-center">{reader && <Link href={reader} prefetch={false} onClick={(event) => {
    if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && event.button === 0) {
      event.currentTarget.closest('dialog')?.close();
    }
  }}>{t('brain.library.viewChunk')}</Link>}{original && <a href={original} target="_blank" rel="noreferrer">{t('brain.library.original')}</a>}</div>;
}

function Cited({ point }: { point: CitedPoint }) {
  const t = useT();
  return <div className="min-w-0">
    <div className="min-w-0 break-words text-sm leading-6">{point.nombre && <strong>{point.nombre}: </strong>}<ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{point.text}</ReactMarkdown></div>
    <blockquote className="mt-1 min-w-0 break-words border-l-2 border-teal-300 pl-3 text-sm leading-6 text-gray-300"><ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{point.citation.quote}</ReactMarkdown></blockquote>
    <p className="mt-1 text-xs text-gray-500">{citationLine(t, point.citation)}</p>
    {links(t, point.citation)}
  </div>;
}

function Analysis({ result }: { result: LibraryAnswer }) {
  const t = useT();
  const f = useFormat();
  const a = result.analysis;
  if (!a) return null;
  return <div className="flex flex-col gap-4">
    <section><h3 className="text-sm font-semibold text-teal-300">{t('brain.library.thesis')}</h3>
      <ol className="mt-2 flex list-decimal flex-col gap-3 pl-5">{a.tesis.map((p, i) => <li key={i}><Cited point={p} /></li>)}</ol></section>
    <section><h3 className="text-sm font-semibold text-teal-300">{t('brain.library.whatWouldProveMeWrong')}</h3><div className="mt-2"><Cited point={a.error} /></div></section>
    <section><h3 className="text-sm font-semibold text-teal-300">{t('brain.library.scenarios')}</h3>
      <ul className="mt-2 flex flex-col gap-2">{a.escenarios.map((s, i) => <li key={i} className="text-sm"><strong>{s.nombre}</strong> · {f.formatPercent(s.probabilidad, { fromRatio: false, digits: 0 })}<span className="block text-gray-400">{t('brain.library.trigger', { trigger: s.disparador })}</span></li>)}</ul>
      <p className="mt-1 text-xs text-gray-500">{libraryText(a.probabilidades, t)}</p></section>
    <section><h3 className="text-sm font-semibold text-teal-300">{t('brain.library.mentalModels')}</h3>
      <ul className="mt-2 flex flex-col gap-3">{a.modelos.map((p, i) => <li key={i}><Cited point={p} /></li>)}</ul></section>
    <section><h3 className="text-sm font-semibold text-teal-300">{t('brain.library.whatIDontKnow')}</h3>
      <ul className="mt-2 list-disc pl-5 text-sm text-gray-300">{a.no_se.map((t, i) => <li key={i}>{t}</li>)}</ul></section>
    <p className="text-xs text-gray-400">{libraryText(a.aviso, t)}</p>
  </div>;
}

export function BrainLibraryAnswer({ result }: { result: LibraryAnswer }) {
  const t = useT();
  // Respuesta sin datos: sin mensaje, análisis ni fragmentos. Sin un copy
  // propio el panel solo pintaba la nota «solo texto» y el usuario no sabía
  // que la biblioteca no tenía nada sobre su pregunta.
  const notice = libraryNotice(result.message, t);
  const empty = !notice && !result.analysis && result.answers.length === 0;
  return <div className="flex flex-col gap-4">
    {empty && <p role="status" className="text-sm text-gray-400">{libraryEmptyCopy(result.status, t)}</p>}
    {notice && <p className="text-sm text-gray-400">{notice}</p>}
    {result.retrieval === 'solo_texto' && <p className="text-xs text-gray-500">{t('brain.library.textOnlyNote')}</p>}
    {result.degraded?.includes('knowledge_rag_v2') && <p role="status" className="text-xs text-gray-500">{t('brain.library.partialSearchNote')}</p>}
    {!result.degraded?.includes('knowledge_rag_v2') && result.degraded?.some((code) => code.startsWith('knowledge_rag_v2_')) && <p role="status" className="text-xs text-gray-500">{t('brain.library.partialIndexNote')}</p>}
    <Analysis result={result} />
    {result.answers.map((answer, index) => <article key={`${answer.citation.chunk_id}-${index}`} className="min-w-0 border-t border-gray-800 pt-3">
      {answer.text && <div className="mb-2 min-w-0 break-words text-sm leading-6"><ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{answer.text}</ReactMarkdown></div>}
      <blockquote className="min-w-0 break-words border-l-2 border-teal-300 pl-3 text-sm leading-6 text-gray-300"><ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{answer.citation.quote}</ReactMarkdown></blockquote>
      <p className="mt-2 text-xs text-gray-500">{citationLine(t, answer.citation)}</p>
      {links(t, answer.citation)}
    </article>)}
  </div>;
}

