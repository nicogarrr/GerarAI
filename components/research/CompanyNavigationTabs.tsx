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
 * Fila de pestañas de la ficha: índice fijo (sticky) también en móvil, no
 * solo en escritorio, para no perder de qué empresa se lee ni tener que
 * subir a cambiar de pestaña en fichas largas. Las tres pestañas reparten
 * el ancho con objetivo de 48 px, sin scroll horizontal. En móvil las
 * etiquetas pueden ocupar dos líneas, y el ticker fijo va arriba para
 * no quitarles ancho. `scroll={false}`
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
  // La barra se pega bajo la cabecera al bajar por una pestaña larga
  // (Valoración) y enseña el ticker, en móvil igual que en escritorio.
  // El centinela detecta el pegado para mostrar el chip.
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
        className="sticky top-[var(--shell-top)] z-30 -mx-1 flex flex-wrap items-stretch gap-x-1 sm:items-center sm:gap-2 border-b border-gray-700/50 bg-surface-0/95 px-1 pb-1 backdrop-blur"
        data-testid="company-navigation"
      >
        {ticker ? (
          <span
            aria-hidden="true"
            data-testid="company-navigation-ticker"
            className={`${stuck ? 'inline-flex' : ''} hidden min-w-0 basis-full items-center py-0.5 text-sm font-bold tracking-tight text-gray-100 sm:min-h-12 sm:shrink-0 sm:basis-auto sm:py-0 sm:pr-2 sm:text-base`}
          >
            {ticker}
          </span>
        ) : null}
        {tabs.map((tab) => (
          <Link
            aria-current={tab.active ? 'page' : undefined}
            className={`inline-flex min-h-12 flex-1 min-w-0 items-center justify-center whitespace-normal rounded-t-lg border-b-2 px-1 py-2 text-center text-sm font-medium transition-colors sm:flex-none sm:whitespace-nowrap sm:px-3.5 sm:py-2.5 ${tab.active ? 'border-teal-400 bg-surface-2/40 text-gray-50' : 'border-transparent text-gray-400 hover:bg-surface-2/30 hover:text-gray-200'}`}
            href={tab.href}
            key={tab.key}
            onNavigate={() => {
              // Pulsar la pestaña activa cancela la navegación pendiente a
              // otra: sin limpiar el intento, el watchdog avisaba a los
              // 10 s de una navegación atascada que el usuario ya había
              // deshecho volviendo a la pestaña en la que estaba.
              if (tab.active) {
                setAttempt(null);
                setStalledHref(null);
                return;
              }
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
            <span className="min-w-0 [overflow-wrap:anywhere]">{tab.label}</span>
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
