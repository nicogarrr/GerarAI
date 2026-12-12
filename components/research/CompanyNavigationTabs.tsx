'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';

import { LinkPendingIndicator } from '@/components/layout/LinkPendingIndicator';
import { useT } from '@/lib/i18n/client';
import type { TabKey } from '@/lib/research/research-views';

export type CompanyNavigationTab = {
  key: TabKey;
  href: string;
  label: string;
  active: boolean;
};

/**
 * Si la URL aún no coincide con el destino, solo sabemos que la navegación
 * no terminó. Tras el límite ofrecemos cargar la misma vista mediante un
 * enlace normal, sin atribuir la demora al servidor ni prometer éxito.
 */
const STALLED_NAVIGATION_MS = 10_000;

/**
 * Fila de pestañas de la ficha. Móvil primero: las tres pestañas en UNA fila
 * sin salto (orden de Nicolás 12-dic-2026: la tercera caía debajo). Etiquetas
 * compactas en móvil para que quepan a 360 px en es y en; si un idioma futuro
 * no cupiera, scroll horizontal con desvanecido como indicador, nunca salto
 * de fila. `scroll={false}`
 * porque todas las pestañas son la MISMA ruta con otro `?view=`: sin el
 * atributo Next devolvía al usuario al inicio de la página (bug del
 * 19-oct-2026). La marca teal fina dice «estás aquí», como la barra del
 * sidebar.
 */
export function CompanyNavigationTabs({ tabs, activeTab, ariaLabel, ticker }: { tabs: CompanyNavigationTab[]; activeTab: TabKey; ariaLabel: string; ticker?: string }) {
  const t = useT();
  const nextAttemptId = useRef(0);
  const [attempt, setAttempt] = useState<{ id: number; href: string } | null>(null);
  const [stalledHref, setStalledHref] = useState<string | null>(null);
  // Escritorio (A21): la barra se pega bajo la cabecera al bajar por una
  // pestaña larga (Valoración) y enseña el ticker, para no perder de qué
  // empresa es lo que se lee ni tener que subir a cambiar de pestaña. El
  // centinela detecta el pegado; en móvil no hay sticky y el chip no sale.
  const sentinelRef = useRef<HTMLSpanElement>(null);
  const [stuck, setStuck] = useState(false);
  useEffect(() => {
    const sentinel = sentinelRef.current;
    if (!sentinel || typeof IntersectionObserver !== 'function') return;
    const observer = new IntersectionObserver(
      ([entry]) => setStuck(!entry.isIntersecting && entry.boundingClientRect.top < 0),
      // La cabecera mide --header-h (3.5rem = 56px): el centinela «sale»
      // cuando la barra llega a su posición pegada.
      { rootMargin: '-57px 0px 0px 0px' },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, []);

  // La navegación se confirma cuando la vista activa cambia: limpiar.
  useEffect(() => {
    setAttempt(null);
    setStalledHref(null);
  }, [activeTab]);

  useEffect(() => {
    if (!attempt) return;
    const timer = setTimeout(() => {
      if (attempt.id === nextAttemptId.current && `${window.location.pathname}${window.location.search}` !== attempt.href) {
        setStalledHref(attempt.href);
      }
    }, STALLED_NAVIGATION_MS);
    return () => clearTimeout(timer);
  }, [attempt]);

  const stalledTab = stalledHref ? tabs.find((tab) => tab.href === stalledHref) : undefined;

  return (
    <>
      <span ref={sentinelRef} aria-hidden="true" className="block h-px" />
      <nav
        aria-label={ariaLabel}
        className="-mx-1 flex flex-nowrap items-center gap-x-0.5 overflow-x-auto border-b border-gray-700/50 px-1 pb-px [mask-image:linear-gradient(to_right,black_calc(100%-24px),transparent)] [scrollbar-width:none] sm:gap-x-1.5 sm:[mask-image:none] md:sticky md:top-[var(--shell-top)] md:z-30 md:bg-surface-0/95 md:backdrop-blur"
        data-testid="company-navigation"
      >
        {ticker ? (
          <span
            aria-hidden="true"
            data-testid="company-navigation-ticker"
            className={`${stuck ? 'md:inline-flex' : ''} hidden min-h-[44px] items-center pr-2 text-sm font-bold tracking-tight text-gray-100`}
          >
            {ticker}
          </span>
        ) : null}
        {tabs.map((tab) => (
          <Link
            aria-current={tab.active ? 'page' : undefined}
            className={`inline-flex min-h-[44px] shrink-0 items-center whitespace-nowrap rounded-t-lg border-b-2 px-2 py-2.5 text-[13px] font-medium tracking-tight transition-colors sm:px-3.5 sm:text-sm sm:tracking-normal ${tab.active ? 'border-teal-400 bg-surface-2/40 text-gray-50' : 'border-transparent text-gray-500 hover:bg-surface-2/30 hover:text-gray-200'}`}
            href={tab.href}
            key={tab.key}
            onNavigate={() => {
              if (tab.active) return;
              // Next calls onNavigate only for a same-tab client navigation.
              setAttempt({ id: ++nextAttemptId.current, href: tab.href });
              setStalledHref(null);
            }}
            // Sin prefetch: las 3 pestañas entran en viewport a la vez y cada
            // prefetch dispara el render RSC completo de esa vista (medido en
            // prod 5-nov-2026: 5-6 peticiones _rsc por ficha, 200-450 ms de
            // servidor cada una, con workspaces de backend por pestaña). Con la
            // VM al límite eso multiplica CPU por vistas que quizá no se abran;
            // al pulsar, la navegación tarda lo mismo que hoy el prefetch.
            prefetch={false}
            scroll={false}
          >
            {tab.label}
            <LinkPendingIndicator />
          </Link>
        ))}
      </nav>
      {stalledTab ? (
        <p className="mt-2 text-sm text-gray-400" role="status">
          {t('ui.system.navigationStillPending')}{' '}
          <a className="font-medium text-teal-300 underline hover:text-teal-200" href={stalledTab.href}>
            {stalledTab.label}
          </a>
        </p>
      ) : null}
    </>
  );
}
