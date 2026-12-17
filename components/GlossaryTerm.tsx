'use client';

import { Info } from 'lucide-react';

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { glossaryEntry, moatGlossaryKey, moatLabel, type GlossaryEntry, type GlossaryKey } from '@/lib/glossary';
import { useT } from '@/lib/i18n/client';
import { useExperienceMode } from '@/components/ui/experience-mode';

interface GlossaryTermProps {
  /** Clave del glosario (ver lib/glossary.ts). */
  k: GlossaryKey;
  /** Texto visible; por defecto, el término del glosario. */
  children?: React.ReactNode;
  /** Muestra la viñeta (i) junto al texto (por defecto sí). */
  icon?: boolean;
}

/**
 * Término con tooltip didáctico: subrayado punteado + definición al pasar
 * el ratón, al enfocar con teclado o al TOCAR en móvil. El disparador es
 * un <button> real (A24-2): el span enfocable anterior no recibía
 * foco fiable al tocar en iOS/Android y la definición quedaba solo-hover.
 * Aceptado por componentes server.
 */
export function GlossaryTerm({ k, children, icon = true }: GlossaryTermProps) {
  const t = useT();
  const entry = glossaryEntry(k, t);
  // Simple: la jerga no se da por sabida. El termino es un objetivo
  // tactil de 44 px con la (i) de 16 px en teal (antes 12 px gris sobre
  // texto corrido: ni se veia ni se acertaba), la definicion del tooltip
  // sube a 14 px y el nombre accesible lleva termino + definicion, para
  // lector de pantalla sin depender del tooltip. Intermedio/Experto no
  // cambian: mismo dato, distinta densidad.
  const simple = useExperienceMode() === 'principiante';
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          data-glossary-term={k}
          aria-label={
            simple
              ? (() => {
                  const visible = typeof children === 'string' ? children.trim() : '';
                  const prefix =
                    visible && !entry.term.toLowerCase().includes(visible.toLowerCase())
                      ? `${visible} (${entry.term})`
                      : entry.term;
                  return `${prefix}: ${entry.short}`;
                })()
              : undefined
          }
          className={simple
            ? 'inline-flex min-h-12 min-w-12 cursor-help items-center gap-1 text-left underline decoration-dotted decoration-teal-300/70 underline-offset-4'
            : 'cursor-help text-left underline decoration-dotted decoration-gray-500 underline-offset-4'}
        >
          {children ?? entry.term}
          {icon ? <Info aria-hidden="true" className={simple ? 'h-5 w-5 shrink-0 text-accent-ink' : 'ml-1 inline h-3 w-3 align-baseline text-ink-muted'} /> : null}
        </button>
      </TooltipTrigger>
      <TooltipContent className={simple ? 'text-sm leading-6' : undefined}>
        <GlossaryEntryContent entry={entry} />
      </TooltipContent>
    </Tooltip>
  );
}

/** Contenido del tooltip: definición y, si la entrada los trae, ventaja, fragilidad y ejemplo genérico. Sin esos campos no se inventa nada. */
export function GlossaryEntryContent({ entry }: { entry: GlossaryEntry }) {
  const t = useT();
  return (
    <>
      <p className="font-semibold text-ink-heading">{entry.term}</p>
      <p className="mt-1 text-chrome-ink">{entry.short}</p>
      {entry.source ? <p className="mt-2 text-xs text-ink-secondary"><span className="font-medium text-accent-ink">{t('glossary.source_label')}: </span>{entry.source}</p> : null}
      {entry.advantages ? <p className="mt-2 text-xs text-ink-secondary"><span className="font-medium text-accent-ink">+ </span>{entry.advantages}</p> : null}
      {entry.disadvantages ? <p className="mt-2 text-xs text-ink-secondary"><span className="font-medium text-rose-400 appearance-light:text-feedback-error-ink">− </span>{entry.disadvantages}</p> : null}
      {entry.example ? <p className="mt-2 text-xs italic text-ink-muted">{entry.example}</p> : null}
    </>
  );
}

interface MoatTermProps {
  /** Clave de moat del backend (p. ej. `network_effects`). */
  type: string;
}

/**
 * Etiqueta de moat en español con su definición en tooltip. Si el backend
 * manda una clave desconocida, muestra el texto sin tooltip (sin inventar).
 */
export function MoatTerm({ type }: MoatTermProps) {
  const t = useT();
  const key = moatGlossaryKey[type];
  if (!key) return <span className="font-medium text-ink-emphasis">{moatLabel(type, t)}</span>;
  return (
    <GlossaryTerm k={key} icon={false}>
      <span className="font-medium text-ink-emphasis">{moatLabel(type, t)}</span>
    </GlossaryTerm>
  );
}
