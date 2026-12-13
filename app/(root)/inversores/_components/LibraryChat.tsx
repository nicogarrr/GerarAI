'use client';

import { useEffect, useRef } from 'react';
import { BrainGlassesIcon } from '@/components/brain/BrainGlassesIcon';
import { BRAIN_LIBRARY_CONTEXT_ID, openBrain, type KnowledgeBrainContext } from '@/lib/brain/open-brain';

type LibraryChatProps = {
  scope?: KnowledgeBrainContext['scope'];
  authors?: string[];
  documentId?: number;
  thesisVersionId?: number;
  documentTitle?: string;
  /** Ticker con el que se abre el chat de biblioteca (W-G7): filtra la doctrina a sus documentos. */
  ticker?: string;
  /** Texto del botón compacto; lo pasa la página con t(), como en /inversores/cartas. */
  label: string;
  className?: string;
};

/**
 * Acceso al Cerebro desde las páginas de doctrina (Biblioteca, cartas, lector).
 *
 * Antes el Cerebro se incrustaba aquí como un panel de 780 px en mitad de la
 * página (entre las pestañas y el contenido de /knowledge): Nico lo quería
 * como en el resto de la app, pequeño abajo a la derecha y plegado. Ahora la
 * página solo declara su contexto en un marcador oculto (que el Cerebro
 * global del layout lee para preguntar a esta biblioteca al abrirse) y ofrece
 * un botón compacto que abre ese mismo Cerebro flotante. No hay un segundo
 * asistente: es el mismo panel, con la misma conversación.
 */
export function LibraryChat({ scope = 'letters', authors = [], documentId, thesisVersionId, documentTitle, ticker, label, className = '' }: LibraryChatProps) {
  const buttonRef = useRef<HTMLButtonElement>(null);
  // El botón llega en el HTML del servidor, clicable antes de hidratar: el
  // script inline del layout (lib/early-open) retiene ese clic y GlobalBrain
  // lo consume al montar. `data-hydrated` aparta al script desde que el
  // onClick vive, así ninguna apertura se produce dos veces.
  useEffect(() => { buttonRef.current?.setAttribute('data-hydrated', '1'); }, []);
  const knowledge: KnowledgeBrainContext = {
    scope,
    authors,
    ...(documentId ? { documentId } : {}),
    ...(thesisVersionId ? { thesisVersionId } : {}),
    ...(documentTitle ? { documentTitle } : {}),
    ...(ticker?.trim() ? { ticker: ticker.trim() } : {}),
  };
  return (
    <>
      <span
        hidden
        id={BRAIN_LIBRARY_CONTEXT_ID}
        data-scope={scope}
        data-authors={JSON.stringify(authors)}
        data-document-id={documentId}
        data-thesis-version-id={thesisVersionId}
        data-document-title={documentTitle}
        data-ticker={ticker?.trim() || undefined}
      />
      <button
        type="button"
        ref={buttonRef}
        data-early-open="brain"
        onClick={() => openBrain({ knowledge })}
        className={`inline-flex h-11 w-full items-center justify-center gap-2 rounded-md border border-indigo-500/40 bg-indigo-950/30 px-4 text-sm font-medium text-indigo-200 transition hover:border-indigo-400/60 hover:text-white sm:w-auto ${className}`}
      >
        <BrainGlassesIcon aria-hidden="true" className="h-5 w-5 shrink-0 object-contain" />
        {label}
      </button>
    </>
  );
}
