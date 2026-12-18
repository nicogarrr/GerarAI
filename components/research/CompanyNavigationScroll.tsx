'use client';

import { useEffect, useRef } from 'react';

/**
 * Deja la pestaña activa ([aria-current="page"]) completamente visible en el
 * carril horizontal de la ficha SIN mover la página: scrollIntoView también
 * desplaza los ancestros verticales (la ventana salta si el carril está
 * fuera de vista o pegajoso), así que solo se ajusta el scrollLeft del
 * propio carril, y solo lo justo para revelar la pestaña (si ya se ve
 * entera, no se toca nada).
 *
 * El efecto corre al montar, cuando cambia qué enlace lleva aria-current
 * (misma ruta con otro ?view=, scroll={false}: el componente no se remonta)
 * y al redimensionar/rotar (móvil <-> escritorio la activa puede quedar
 * fuera). Mutaciones que no cambian la activa no re-desplazan el carril:
 * el usuario puede haberlo movido a mano para explorar.
 */
export function CompanyNavigationScroll() {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const nav = ref.current?.parentElement;
    if (!nav) return;
    let lastActive: HTMLElement | null = null;
    const ensureVisible = (force = false) => {
      const active = nav.querySelector('[aria-current="page"]');
      if (!(active instanceof HTMLElement)) {
        lastActive = null;
        return;
      }
      if (!force && active === lastActive) return;
      lastActive = active;
      if (!nav.clientWidth) return;
      const navRect = nav.getBoundingClientRect();
      const activeRect = active.getBoundingClientRect();
      if (!activeRect.width) return;
      // Posición de la pestaña dentro del contenido del carril.
      const left = activeRect.left - navRect.left + nav.scrollLeft;
      const right = left + activeRect.width;
      const margin = 8;
      let target = nav.scrollLeft;
      if (activeRect.width + margin * 2 >= nav.clientWidth || left - margin < target) {
        target = left - margin;
      } else if (right + margin > target + nav.clientWidth) {
        target = right + margin - nav.clientWidth;
      }
      target = Math.max(0, target);
      if (target === nav.scrollLeft) return;
      try {
        nav.scrollTo({ left: target, behavior: 'instant' as ScrollBehavior });
      } catch {
        nav.scrollLeft = target;
      }
    };
    ensureVisible();
    const observer = new MutationObserver(() => ensureVisible());
    observer.observe(nav, { attributes: true, attributeFilter: ['aria-current'], subtree: true });
    const onResize = () => ensureVisible(true);
    window.addEventListener('resize', onResize);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', onResize);
    };
  }, []);
  return <span ref={ref} className="hidden" aria-hidden="true" />;
}
