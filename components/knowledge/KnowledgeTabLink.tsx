'use client';

import Link from 'next/link';
import type { ComponentProps } from 'react';

/** Enlace real (URL, historial y Enter) con activación por Espacio como pestaña. */
export function KnowledgeTabLink({ onKeyDown, ...props }: ComponentProps<typeof Link>) {
  return (
    <Link
      {...props}
      onKeyDown={(event) => {
        if (event.key === ' ' && !event.defaultPrevented && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
          event.preventDefault();
          if (!event.repeat) event.currentTarget.click();
        }
        onKeyDown?.(event);
      }}
    />
  );
}
