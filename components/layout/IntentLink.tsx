'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useRef, useState, type ComponentProps, type MouseEvent } from 'react';
import { loadSpanishAreas } from '@/lib/i18n/messages';
import { spanishAreasForPath } from '@/lib/i18n/route-areas';

/**
 * Enlace de navegacion que precarga la pagina COMPLETA solo cuando el usuario
 * muestra intencion (raton encima o foco de teclado), no al montar el menu.
 * En tactil no se precarga al tocar: el touchstart llega un instante antes
 * del clic, asi que la precarga no adelanta nada y compite con la propia
 * navegacion del toque (doble render RSC del destino en el movil, p. ej.
 * la barra inferior, que parecia no navegar).
 *
 * Antes cada carga de pagina disparaba `prefetch` forzado de todos los
 * destinos del menu (Sidebar + NavItems repiten los mismos ~16 destinos):
 * ~32 renders de servidor de 1-2,5 s que competian con los datos de la propia
 * pagina. Con intencion, la navegacion sigue siendo instantanea para el
 * destino al que el usuario se dirige.
 *
 * Respuesta inmediata al clic (retest dd8df1b4, «navegacion con retardo»):
 * sin precarga (tactil, o clic nada mas posar el raton) el esqueleto de la
 * ruta solo aparece cuando llega el primer trozo RSC, y hasta entonces la
 * pantalla anterior no da ninguna senal: parece que el toque no ha hecho
 * nada y se vuelve a tocar. Al clic valido se pinta al instante una barra
 * fina superior (2 px, sin mover nada) y el enlace queda aria-busy; se
 * retira en cuanto cambia la ruta o a los 15 s si la navegacion no llega.
 * No es un indicador de progreso inventado: solo dice «tu clic va en
 * camino», el esqueleto de la ruta sigue siendo el estado de carga real.
 */
export default function IntentLink(props: Omit<ComponentProps<typeof Link>, 'prefetch'>) {
    const [intent, setIntent] = useState(false);
    const [pending, setPending] = useState(false);
    const pathname = usePathname();
    const pendingFrom = useRef<string | null>(null);
    const pendingTo = useRef<string | null>(null);
    const { onPointerEnter, onFocus, onClick, children, className, ...rest } = props;

    // La navegacion ha llegado (o se ha ido a otra ruta): fuera la barra.
    useEffect(() => {
        if (pendingFrom.current !== null && pathname !== pendingFrom.current) {
            pendingFrom.current = null;
            pendingTo.current = null;
            setPending(false);
        }
    }, [pathname]);

    // Llegada a destino con la misma ruta y otra query (p. ej. pestanas
    // de /propicks): el pathname no cambia, asi que se comprueba la URL
    // completa. Techo de seguridad de 15 s: si el RSC no resuelve, la
    // barra no se queda puesta para siempre (el TimedFallback de la ruta
    // declara el error con reintento).
    useEffect(() => {
        if (!pending) return;
        const check = setInterval(() => {
            const current = `${pathname ?? window.location.pathname}${window.location.search}`;
            if (pendingTo.current !== null && current === pendingTo.current) {
                pendingFrom.current = null;
                pendingTo.current = null;
                setPending(false);
            }
        }, 250);
        const timer = setTimeout(() => {
            pendingFrom.current = null;
            pendingTo.current = null;
            setPending(false);
        }, 15_000);
        return () => {
            clearInterval(check);
            clearTimeout(timer);
        };
    }, [pending]);

    const handleClick = (event: MouseEvent<HTMLAnchorElement>) => {
        onClick?.(event);
        if (event.defaultPrevented) return;
        // Solo navegacion normal en esta pestana: clic modificado, boton
        // central o destino en otra pestana no navegan aqui.
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        if (rest.target && rest.target !== '_self') return;
        const href = typeof rest.href === 'string' ? rest.href : null;
        if (!href || !href.startsWith('/') || href.startsWith('//')) return;
        // Mismo destino (misma ruta y query; el ancla llega al instante):
        // no hay navegacion que anunciar. Misma ruta con OTRA query sí
        // navega (p. ej. /portfolio desde /portfolio?tab=movimientos
        // limpia la pestaña): antes se tragaba el aviso y el toque
        // parecía muerto hasta que llegaba el RSC.
        let target: URL;
        try {
            target = new URL(href, window.location.origin);
        } catch {
            return;
        }
        const current = `${pathname ?? window.location.pathname}${window.location.search}`;
        const destination = `${target.pathname}${target.search}`;
        if (destination === current) return;
        pendingFrom.current = pathname;
        // Sin ancla: la llegada se comprueba contra ruta+query, y un
        // destino con #seccion nunca igualaba la URL observada, así que
        // la barra se quedaba puesta los 15 s enteros ya en destino.
        pendingTo.current = destination;
        setPending(true);
    };

    const triggerIntent = () => {
        setIntent(true);
        const href = typeof rest.href === 'string' ? rest.href : null;
        if (href && href.startsWith('/') && !href.startsWith('//')) {
            void loadSpanishAreas(spanishAreasForPath(href)).catch(() => {});
        }
    };

    // El destino tocado se apaga al instante (opacity-60): la barra
    // superior sola (2 px) no se lee como «este botón ya va», sobre
    // todo en la barra inferior móvil, y se volvía a tocar.
    return (
        <Link
            {...rest}
            prefetch={intent ? true : false}
            className={pending ? `${className ?? ''} opacity-60` : className}
            aria-busy={pending || undefined}
            data-nav-pending={pending || undefined}
            onPointerEnter={(event) => {
                // Un toque también puede emitir mouseenter y foco de
                // compatibilidad. No son intención de precargar.
                if (event.pointerType === 'mouse') triggerIntent();
                onPointerEnter?.(event);
            }}
            onFocus={(event) => {
                if (event.currentTarget.matches(':focus-visible')) triggerIntent();
                onFocus?.(event);
            }}
            onClick={handleClick}
        >
            {children}
            {pending ? (
                <span
                    aria-hidden="true"
                    data-nav-progress
                    className="pointer-events-none fixed inset-x-0 top-0 z-[60] h-0.5 origin-left animate-pulse bg-teal-300"
                />
            ) : null}
        </Link>
    );
}
