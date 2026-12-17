'use client';

import { useEffect, useRef, type ReactNode } from 'react';

/** Native disclosure keeps forms mounted and supports direct settings links. */
export default function SettingsSection({ id, title, description, children }: {
  id: string; title: string; description: string; children: ReactNode;
}) {
  const ref = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const reveal = () => {
      if (window.location.hash === `#${id}` && ref.current) {
        ref.current.open = true;
      }
    };
    const onAnchorClick = (event: MouseEvent) => {
      const anchor = event.target instanceof Element ? event.target.closest('a') : null;
      if (anchor?.getAttribute('href') === `#${id}` && ref.current) ref.current.open = true;
    };
    reveal();
    document.addEventListener('click', onAnchorClick);
    window.addEventListener('hashchange', reveal);
    return () => {
      window.removeEventListener('hashchange', reveal);
      document.removeEventListener('click', onAnchorClick);
    };
  }, [id]);
  return (
    <details className="scroll-mt-24 rounded-2xl border border-theme-separator/50 bg-surface-1 p-5 sm:p-6" id={id} ref={ref}>
      <summary className="min-h-11 cursor-pointer text-ink-heading marker:text-accent-ink">
        <span className="ml-1 text-lg font-semibold">{title}</span>
        <span className="mt-2 block text-base leading-relaxed text-foreground">{description}</span>
      </summary>
      <div className="mt-5">{children}</div>
    </details>
  );
}
