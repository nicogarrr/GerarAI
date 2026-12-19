"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { LinkPendingIndicator } from "@/components/layout/LinkPendingIndicator";
import { useT } from "@/lib/i18n/client";
import type { TranslationKey as Key } from "@/lib/i18n/t";

const TABS: ReadonlyArray<readonly [string, Key]> = [
  ["/calendar", 'calendar.tabs.catalizadores'],
  // Resultados, dividendos e IPOs son páginas propias del calendario
  // (A15): sin pestaña, /calendar/ipos no tenía ningún enlace entrante
  // y las otras dos solo se alcanzaban desde avisos sueltos.
  ["/calendar/resultados", 'calendar.tabs.resultados'],
  ["/calendar/dividendos", 'calendar.tabs.dividendos'],
  ["/calendar/ipos", 'calendar.tabs.ipos'],
  ["/macro-calendar", 'calendar.tabs.macro'],
  // Acciones corporativas monta esta misma barra (layout compartido):
  // sin pestaña propia la barra llegaba «arrastrada», sin ningún activo.
  ["/corporate-actions", 'calendar.tabs.accionesCorporativas'],
  ["/calendar/suscripcion", 'calendar.tabs.suscripcion'],
] as const;

export function CalendarTabs() {
  const ti = useT();
  const pathname = usePathname();
  const navRef = useRef<HTMLElement>(null);
  // Indicador de más pestañas fuera de pantalla: en 390px la tira de pestañas
  // se cortaba sin ninguna pista de que había más.
  const [more, setMore] = useState({ left: false, right: false });
  const updateMore = useCallback(() => {
    const nav = navRef.current;
    if (!nav) return;
    const left = nav.scrollLeft > 4;
    const right = nav.scrollLeft + nav.clientWidth < nav.scrollWidth - 4;
    setMore((prev) => (prev.left === left && prev.right === right ? prev : { left, right }));
  }, []);
  const reveal = useCallback((target?: HTMLElement | null) => {
    const nav = navRef.current;
    const active = target ?? nav?.querySelector<HTMLElement>('[aria-current="page"]');
    if (nav && active) {
      // Scroll mínimo "nearest": solo se desplaza si la pestaña activa no es
      // ya visible entera. Centrar siempre recortaba la primera pestaña en
      // móvil aunque la activa cupiera sin desplazamiento.
      const left = active.offsetLeft - nav.offsetLeft;
      const right = left + active.offsetWidth;
      if (left < nav.scrollLeft) {
        nav.scrollLeft = Math.max(0, left - 8);
      } else if (right > nav.scrollLeft + nav.clientWidth) {
        nav.scrollLeft = right - nav.clientWidth + 8;
      }
    }
    updateMore();
  }, [updateMore]);
  useEffect(() => { reveal(); }, [pathname, reveal]);
  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    // También cambia el espacio útil si la barra se estrecha sin girar el
    // móvil o si una fuente tardía ensancha los enlaces anteriores.
    const observer = new ResizeObserver(() => {
      // Al tocar otra pestaña, el indicador ensancha el enlace antes de
      // cambiar la ruta. No volver a la página anterior en plena espera.
      const focused = nav.querySelector<HTMLElement>("a:focus-visible");
      const pending = nav.querySelector("[data-calendar-pending]:not(:empty)")?.closest("a");
      reveal(focused ?? pending);
    });
    observer.observe(nav);
    nav.querySelectorAll("a").forEach((link) => observer.observe(link));
    return () => observer.disconnect();
  }, [reveal]);
  // La pestaña activa es la de href más largo que encaja: /calendar/resultados
  // no debe encender también /calendar.
  const activeHref = TABS.map(([href]) => href)
    .filter((href) => pathname === href || pathname.startsWith(`${href}/`))
    .sort((a, b) => b.length - a.length)[0];
  return (
    // Compensar solo el gutter del shell, sin invadir el safe area.
    <div className="relative mx-auto mb-4 w-full min-w-0 max-w-7xl max-sm:-mx-[var(--shell-gutter)] max-sm:w-auto">
    <nav
      ref={navRef}
      onScroll={updateMore}
      onFocus={(event) => {
        // No mover el enlace bajo el dedo entre el toque y el clic.
        if (event.target.matches(":focus-visible")) reveal(event.target);
      }}
      aria-label={ti('calendar.tabs.navAria')}
      className="scroll-affordance-x flex w-full min-w-0 flex-nowrap gap-0.5 overflow-x-auto border-b border-gray-800 px-2 py-2 sm:gap-1 sm:px-6"
    >
      {TABS.map(([href, labelKey]) => {
        const active = href === activeHref;
        return (
          <Link
            aria-current={active ? "page" : undefined}
            className={`relative inline-flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-lg px-2.5 py-2 text-sm sm:px-3 transition-colors ${active ? "bg-teal-300/10 text-teal-300" : "text-gray-400 hover:bg-gray-900 hover:text-gray-100"}`}
            href={href}
            scroll={false}
            key={href}
          >
            {ti(labelKey)}
            <span className="contents" data-calendar-pending=""><LinkPendingIndicator /></span>
          </Link>
        );
      })}
    </nav>
    {more.left && (
      <span aria-hidden="true" data-testid="calendar-tabs-fade-left" className="pointer-events-none absolute inset-y-0 left-0 w-2 bg-gradient-to-r from-background to-transparent" />
    )}
    {more.right && (
      <span aria-hidden="true" data-testid="calendar-tabs-fade-right" className="pointer-events-none absolute inset-y-0 right-0 w-2 bg-gradient-to-l from-background to-transparent" />
    )}
    </div>
  );
}
