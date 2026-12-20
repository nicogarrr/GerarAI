'use client';

import { useId, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';
import { splitNarrativeLinks } from '@/lib/research/narrative-links';
import { cleanThesisText } from '@/lib/research/thesis-text';
import type { ReadingSection } from '@/lib/research/thesis-reading-sections';

/**
 * Citas por afirmación: el enlace a la fuente es un chip táctil de ≥44 px
 * pegado a la frase que lo cita, no una URL cruda ni un enlace de texto de
 * 14 px imposible de tocar en móvil (360-390 px).
 */
function NarrativeText({ text, sourceLabel }: { text: string; sourceLabel: string }) {
  return (
    <>
      {splitNarrativeLinks(text, sourceLabel).map((segment, index) =>
        segment.kind === 'link' ? (
          <a
            key={index}
            href={segment.href}
            target="_blank"
            rel="noopener noreferrer"
            className="mx-0.5 inline-flex min-h-11 min-w-11 items-center justify-center rounded-full border border-teal-900 bg-teal-950/30 px-2.5 align-middle text-sm font-medium whitespace-nowrap text-teal-300 underline decoration-teal-800 underline-offset-2"
          >
            {segment.label}
          </a>
        ) : (
          <span key={index}>{cleanThesisText(segment.value)}</span>
        ),
      )}
    </>
  );
}

/**
 * Lectura narrativa por capítulos: índice (selector) + anterior/siguiente,
 * un capítulo por pantalla y lectura a 16 px/1,75. Antes la narrativa se
 * volcaba entera en la ficha (scroll infinito a 14 px) y en móvil los
 * riesgos quedaban a varias pantallas del resumen. Mismo patrón que el
 * paginador del memorando completo (ThesisMarkdownPager).
 */
export default function ThesisNarrativePager({ sections }: { sections: ReadingSection[] }) {
  const t = useT();
  const [index, setIndex] = useState(0);
  const top = useRef<HTMLDivElement>(null);
  const selectId = useId();
  if (sections.length === 0) return null;
  const safeIndex = Math.min(index, sections.length - 1);
  const section = sections[safeIndex];

  function go(next: number) {
    setIndex(next);
    const el = top.current;
    if (el && el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: 'start' });
  }

  return (
    <div ref={top} className="scroll-mt-[calc(var(--header-h)+1rem)]">
      <div className="sticky top-[var(--header-h)] z-10 -mx-1 flex items-center gap-2 border-b border-gray-800 bg-gray-950/95 px-1 py-2 backdrop-blur">
        <Button
          aria-label={t('research.memoPager.previous')}
          className="min-h-11 min-w-11"
          disabled={safeIndex === 0}
          onClick={() => go(safeIndex - 1)}
          size="icon"
          type="button"
          variant="outline"
        >
          <ChevronLeft className="h-4 w-4" />
        </Button>
        <label className="sr-only" htmlFor={selectId}>
          {t('research.thesisDoc.tocAria')}
        </label>
        <select
          className="h-11 min-w-0 flex-1 rounded-md border border-gray-700 bg-gray-900 px-2 text-base text-gray-100 sm:h-9 sm:text-sm"
          id={selectId}
          onChange={(event) => go(Number(event.target.value))}
          value={safeIndex}
        >
          {sections.map((entry, i) => (
            <option key={`${entry.titulo}-${i}`} value={i}>
              {i + 1}. {entry.titulo}
            </option>
          ))}
        </select>
        <span aria-hidden="true" className="shrink-0 text-sm tabular-nums text-gray-400">
          {safeIndex + 1}/{sections.length}
        </span>
        <span role="status" aria-atomic="true" className="sr-only">
          {section.titulo} — {safeIndex + 1}/{sections.length}
        </span>
        <Button
          aria-label={t('research.memoPager.next')}
          className="min-h-11 min-w-11"
          disabled={safeIndex === sections.length - 1}
          onClick={() => go(safeIndex + 1)}
          size="icon"
          type="button"
          variant="outline"
        >
          <ChevronRight className="h-4 w-4" />
        </Button>
      </div>
      <div className="mt-4 min-w-0 [overflow-wrap:anywhere]">
        <h4 className="text-lg font-semibold text-gray-100">{section.titulo}</h4>
        {section.parrafos.map((parrafo, pIndex) => (
          <p key={pIndex} className="mt-3 text-base leading-7 text-gray-200">
            <NarrativeText text={parrafo} sourceLabel={t('research.memo.source')} />
          </p>
        ))}
      </div>
      <div className="mt-4 flex justify-between gap-2">
        <Button
          className="min-h-11"
          disabled={safeIndex === 0}
          onClick={() => go(safeIndex - 1)}
          type="button"
          variant="outline"
        >
          {t('research.previous')}
        </Button>
        <Button
          className="min-h-11"
          disabled={safeIndex === sections.length - 1}
          onClick={() => go(safeIndex + 1)}
          type="button"
          variant="outline"
        >
          {t('research.next')}
        </Button>
      </div>
    </div>
  );
}
