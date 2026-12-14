'use client';

import { useEffect, useSyncExternalStore } from 'react';
import { useT } from '@/lib/i18n/client';

const ids = ['ibkr', 'telegram', 'fuentes'] as const;

function subscribe(notify: () => void) {
  window.addEventListener('hashchange', notify);
  return () => window.removeEventListener('hashchange', notify);
}

export default function ConnectionShortcuts() {
  const t = useT();
  const labels = { ibkr: 'IBKR', telegram: t('settings.telegram.title'), fuentes: t('settings.sourcesHealth.link') };
  const hash = useSyncExternalStore(subscribe, () => window.location.hash, () => '');

  useEffect(() => {
    // Al llegar desde Alertas, Next desplaza la vista pero no el foco.
    // Los saltos posteriores son enlaces nativos y no desmontan el formulario.
    if (document.activeElement !== document.body) return;
    const target = ids.find(id => window.location.hash === `#${id}`);
    if (target) document.getElementById(target)?.focus({ preventScroll: true });
  }, []);

  return (
    <nav
      aria-label={t('settings.pages.connections.title')}
      className="sticky top-[var(--shell-top)] z-10 grid grid-cols-3 gap-1 rounded-xl border border-gray-700 bg-surface-1 p-1"
    >
      {ids.map(id => (
        <a
          key={id}
          href={`#${id}`}
          aria-current={hash === `#${id}` ? 'location' : undefined}
          className="flex min-h-11 items-center justify-center rounded-lg px-1 text-sm font-medium text-gray-300 hover:bg-surface-2 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-teal-300 aria-[current=location]:bg-teal-400/10 aria-[current=location]:text-teal-300 aria-[current=location]:underline aria-[current=location]:underline-offset-4"
        >
          {labels[id]}
        </a>
      ))}
    </nav>
  );
}
