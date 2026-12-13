'use client';

import type { ReactNode } from 'react';

/** Stay on the same company, tab, and history page. The two anchors use the persisted
 * version ID, never its position in a collapsed group or a display version number. */
export function VersionEvidenceJump({ versionId, back = false, children }: {
  versionId: number;
  back?: boolean;
  children: ReactNode;
}) {
  const origin = `thesis-history-${versionId}`;
  const target = back ? origin : `thesis-claims-${versionId}`;
  return (
    <a className="inline-flex min-h-11 scroll-mt-24 items-center text-sm text-teal-300 underline underline-offset-4"
      id={back ? undefined : origin} href={`#${target}`} onClick={event => {
        if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        // A person opening claims directly may not have this history page mounted.
        const exact = document.getElementById(target);
        const destination = exact ?? (back ? document.getElementById('thesis-history') : null);
        if (!destination) return;
        const details = destination.closest('details');
        if (details) details.open = true;
        if (!exact) {
          event.preventDefault();
          window.location.hash = destination.id;
        }
        destination.focus({ preventScroll: true });
      }}>
      {children}
    </a>
  );
}
