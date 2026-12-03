'use client';

import { useId, useState, type ReactNode } from 'react';
import { AlertTriangle, ChevronDown, Info } from 'lucide-react';

/**
 * Acordeón plegado por defecto que agrupa los avisos y metadatos de estado
 * del desglose SOTP debajo de las cifras principales. Mantiene el contenido en
 * el DOM con `hidden` (igual que `Panel`) para conservar accesibilidad e IDs.
 */
export function SotpNoticesAccordion({
  title,
  countLabel,
  hasAlert = false,
  children,
}: {
  title: string;
  countLabel?: string | null;
  hasAlert?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  return (
    <div
      className={`surface-card rounded-lg border px-3 py-2 ${
        hasAlert ? 'border-amber-800/60 bg-surface-1' : 'border-gray-700/60 bg-surface-1'
      }`}
      data-testid="sotp-notices-accordion"
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((prev) => !prev)}
        className="flex min-h-[44px] w-full items-center justify-between gap-2 text-left text-xs font-medium text-gray-200 hover:text-gray-100 sm:min-h-9"
      >
        <span className="flex min-w-0 items-center gap-2">
          {hasAlert ? (
            <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0 text-amber-300" />
          ) : (
            <Info aria-hidden="true" className="h-4 w-4 shrink-0 text-gray-400" />
          )}
          {/* break-words: truncate cortaba «Estado y avisos del modelo» (164px en ~160px a 375px, medido en prod 3-dic-2026). */}
          <span className="break-words">{title}</span>
          {countLabel ? (
            <span className="shrink-0 rounded-full border border-gray-700/70 bg-surface-2 px-2 py-0.5 text-xs tabular-nums text-gray-400">
              {countLabel}
            </span>
          ) : null}
        </span>
        <ChevronDown
          aria-hidden="true"
          className={`h-4 w-4 shrink-0 text-gray-400 transition-transform ${open ? 'rotate-180' : ''}`}
        />
      </button>
      <div id={panelId} className={open ? 'mt-2 space-y-2 border-t border-gray-800 pt-3' : 'hidden'}>
        {children}
      </div>
    </div>
  );
}
