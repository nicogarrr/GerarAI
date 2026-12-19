'use client';

import { useEffect, useRef, useSyncExternalStore } from 'react';
import { useT } from '@/lib/i18n/client';

const ids = ['ibkr', 'telegram', 'api', 'fuentes', 'salud-fuentes'] as const;
// Ancla histórica de Fuentes personales: unificada en #fuentes.
const aliases: Record<string, (typeof ids)[number]> = { 'fuentes-personales': 'fuentes' };

function subscribe(notify: () => void) {
  window.addEventListener('hashchange', notify);
  return () => window.removeEventListener('hashchange', notify);
}

function targetId() {
  const raw = window.location.hash.slice(1);
  return aliases[raw] ?? (ids.includes(raw as (typeof ids)[number]) ? raw : null);
}

export default function ConnectionShortcuts() {
  const t = useT();
  const navRef = useRef<HTMLElement>(null);
  const labels = { ibkr: 'IBKR', telegram: t('settings.telegram.title'), api: t('settings.apiKeys.title'), fuentes: t('settings.dataProviders.title'), 'salud-fuentes': t('settings.sourcesHealth.title') };
  const hash = useSyncExternalStore(subscribe, () => window.location.hash, () => '');
  const current = hash === '#fuentes-personales' ? '#fuentes' : hash;

  useEffect(() => {
    const nav = navRef.current;
    const scope = nav?.closest<HTMLElement>('main');
    if (!nav || !scope) return;
    // El scroll-padding global reserva la cabecera. Los atajos tienen su
    // propio alto, que cambia con el ancho, idioma y tamaño de letra.
    const margin = '--connections-shortcuts-h';
    const measure = () => {
      const height = `${Math.ceil(nav.getBoundingClientRect().height)}px`;
      if (scope.style.getPropertyValue(margin) !== height) scope.style.setProperty(margin, height);
    };
    measure();
    const navObserver = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    navObserver?.observe(nav, { box: 'border-box' });
    window.addEventListener('resize', measure);

    // Ancla fría: el navegador salta antes de que los paneles de arriba
    // terminen de pintar y la sección queda fuera de sitio. Posicionamos
    // al montar y repetimos mientras el alto cambie (3 s), salvo que la
    // persona ya haya interactuado.
    let interacted = false;
    const mark = () => { interacted = true; };
    const position = () => {
      if (interacted) return;
      const id = targetId();
      if (!id) return;
      const el = document.getElementById(id);
      if (!el) return;
      el.scrollIntoView({ block: 'start' });
      if (document.activeElement === document.body) el.focus({ preventScroll: true });
    };
    position();
    const raf = requestAnimationFrame(position);
    const timers = [300, 1000, 2500].map((ms) => window.setTimeout(position, ms));
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(position) : null;
    observer?.observe(document.body);
    const stop = window.setTimeout(() => observer?.disconnect(), 3000);
    window.addEventListener('wheel', mark, { passive: true });
    window.addEventListener('touchstart', mark, { passive: true });
    window.addEventListener('keydown', mark);
    window.addEventListener('hashchange', position);
    return () => {
      navObserver?.disconnect();
      window.removeEventListener('resize', measure);
      scope.style.removeProperty(margin);
      cancelAnimationFrame(raf);
      timers.forEach((timer) => window.clearTimeout(timer));
      window.clearTimeout(stop);
      observer?.disconnect();
      window.removeEventListener('wheel', mark);
      window.removeEventListener('touchstart', mark);
      window.removeEventListener('keydown', mark);
      window.removeEventListener('hashchange', position);
    };
  }, []);

  return (
    <nav
      ref={navRef}
      aria-label={t('settings.pages.connections.title')}
      className="sticky top-[var(--shell-top)] z-10 grid grid-cols-3 sm:grid-cols-5 gap-1 rounded-xl border border-theme-separator bg-surface-1 p-1"
    >
      {ids.map(id => (
        <a
          key={id}
          href={`#${id}`}
          aria-current={current === `#${id}` ? 'location' : undefined}
          className="flex min-h-11 items-center justify-center rounded-lg px-1 text-center text-base font-medium leading-tight text-chrome-ink hover:bg-surface-2 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent-ink aria-[current=location]:bg-nav-active/10 aria-[current=location]:text-accent-ink aria-[current=location]:underline aria-[current=location]:underline-offset-4"
        >
          {labels[id]}
        </a>
      ))}
    </nav>
  );
}
