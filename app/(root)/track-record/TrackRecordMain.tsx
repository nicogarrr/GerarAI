'use client';

import { useEffect, useRef, type MouseEvent, type ReactNode } from 'react';

const COMPANY_LINK = 'a[data-track-anchor]';

function rememberRow(event: MouseEvent<HTMLElement>) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>(COMPANY_LINK) : null;
  if (!link || link.target === '_blank' || link.hasAttribute('download')) return;

  // Solo referencias de esta entrada del historial, nunca el contenido de
  // las decisiones. No añadir pasos al botón Atrás ni cambiar la URL.
  const expanded = Array.from(event.currentTarget.querySelectorAll('li > details[open]'), (details) =>
    details.parentElement?.querySelector<HTMLAnchorElement>(COMPANY_LINK)?.dataset.trackAnchor,
  ).filter(Boolean);
  try {
    window.history.replaceState({
      ...window.history.state,
      trackRecordReturn: { anchor: link.dataset.trackAnchor, top: link.getBoundingClientRect().top, expanded },
    }, '');
  } catch {
    // Si el navegador no permite escribir el historial, el enlace sigue funcionando.
  }
}

function consumeReturn() {
  try {
    const { trackRecordReturn, ...state } = window.history.state ?? {};
    if (!trackRecordReturn) return null;
    window.history.replaceState(state, '');
    return trackRecordReturn;
  } catch {
    return null;
  }
}

export function TrackRecordMain({ children }: { children: ReactNode }) {
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    const saved = consumeReturn();
    if (!saved || !main.current || document.activeElement !== document.body) return;
    const links = Array.from(main.current.querySelectorAll<HTMLAnchorElement>(COMPANY_LINK));
    const target = links.find((link) => link.dataset.trackAnchor === saved.anchor);
    if (!target) return;

    // ScrollPreserver recupera la posición. Para que siga correspondiendo
    // a la misma fila hay que reabrir también los detalles que la precedían.
    const expanded = new Set(Array.isArray(saved.expanded) ? saved.expanded : []);
    for (const link of links) {
      if (!expanded.has(link.dataset.trackAnchor)) continue;
      const details = link.closest('li')?.querySelector('details');
      if (details) details.open = true;
    }
    // Con Enter o sin sessionStorage puede no haber posición guardada.
    // Mantener la altura de lectura sin forzarla si ya no cabe al girar.
    const rect = target.getBoundingClientRect();
    if (!Number.isFinite(saved.top) || saved.top < 0 || saved.top + rect.height > window.innerHeight) {
      target.focus();
      return;
    }
    target.focus({ preventScroll: true });
    const delta = rect.top - saved.top;
    if (Math.abs(delta) > 1) window.scrollBy({ top: delta, behavior: 'instant' });
  }, []);

  return (
    <main ref={main} id="content" tabIndex={-1} onClickCapture={rememberRow} className="mx-auto flex w-full max-w-4xl flex-col gap-6">
      {children}
    </main>
  );
}
