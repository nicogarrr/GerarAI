"use client"

import * as React from "react"
import * as TabsPrimitive from "@radix-ui/react-tabs"
import { ChevronRight } from "lucide-react"

import { cn } from "@/lib/utils"

function Tabs({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Root>) {
  return (
    <TabsPrimitive.Root
      data-slot="tabs"
      className={cn("flex min-w-0 max-w-full flex-col gap-2", className)}
      {...props}
    />
  )
}

/**
 * UNICO patron de pestanas del producto (A24-2, P1 «tres patrones»):
 * fila unica sin envolver, scroll horizontal con indicio visible
 * (scroll-affordance-x + flecha cuando queda contenido a la derecha) y
 * pestana activa siempre a la vista al montar/cambiar (scroll solo de la
 * lista, nunca de la pagina ni del foco). Antes cada consumidor elegia:
 * flex-wrap que partia en dos filas (Mercado, paper-trading, ProPicks),
 * scroll sin indicio (Ayuda con scrollbar-hide) o scroll con indicio
 * (Cartera/Renta). Los consumidores ya no deben pasar flex-wrap,
 * overflow-* ni scrollbar-hide: solo margenes/ancho. Raíz y envoltorio
 * con min-w-0: sin él, en un padre flex/grid la barra empujaba más allá
 * del hueco y quedaba cortada en vez de desplazar (auditoría 2026-12-14).
 */
function TabsList({
  className,
  children,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.List>) {
  const listRef = React.useRef<HTMLDivElement>(null)
  const [moreRight, setMoreRight] = React.useState(false)

  // Dos trabajos distintos: el indicio de «queda más a la derecha» se
  // recalcula al desplazar; traer la activa a la vista solo al montar, al
  // cambiar de pestaña o al cambiar el ancho. Antes un único update hacía
  // ambas cosas y también corría en cada scroll: al intentar desplazar la
  // tira en móvil, el listener devolvía el scroll a la pestaña activa y
  // las demás parecían solapadas/inalcanzables (Cartera, 8 pestañas).
  const updateMoreRight = React.useCallback(() => {
    const el = listRef.current
    if (!el) return
    const remaining = el.scrollWidth - el.clientWidth - el.scrollLeft
    setMoreRight(el.scrollWidth > el.clientWidth + 1 && remaining > 1)
  }, [])

  const scrollActiveIntoView = React.useCallback(() => {
    const el = listRef.current
    if (!el) return
    updateMoreRight()
    const active = el.querySelector<HTMLElement>('[data-state="active"]')
    if (active) {
      const outer = el.getBoundingClientRect()
      const inner = active.getBoundingClientRect()
      const left = outer.left + el.clientLeft
      const right = left + el.clientWidth
      const offset = inner.left < left ? Math.floor(inner.left - left)
        : inner.right > right ? Math.ceil(inner.right - right) : 0
      if (offset) el.scrollLeft += offset
    }
  }, [updateMoreRight])

  React.useEffect(() => {
    scrollActiveIntoView()
    const el = listRef.current
    if (!el) return
    const ro = new ResizeObserver(scrollActiveIntoView)
    ro.observe(el)
    const mo = new MutationObserver(scrollActiveIntoView)
    mo.observe(el, { attributes: true, attributeFilter: ["data-state"], subtree: true })
    // Al desplazar solo se actualiza el indicio: nunca se recentra la
    // activa, o la tira pelea con el dedo del usuario.
    el.addEventListener("scroll", updateMoreRight, { passive: true })
    return () => {
      ro.disconnect()
      mo.disconnect()
      el.removeEventListener("scroll", updateMoreRight)
    }
  }, [scrollActiveIntoView, updateMoreRight])

  return (
    <div className="relative w-full min-w-0 max-w-full">
      <TabsPrimitive.List
        ref={listRef}
        data-slot="tabs-list"
        className={cn(
          "scroll-affordance-x flex h-auto w-full max-w-full snap-x scroll-px-2 flex-nowrap items-center justify-start gap-1 overflow-x-auto rounded-xl border border-gray-700/60 bg-surface-1 p-1 text-muted-foreground",
          // Con gutter visible, el final del scroll no queda bajo él.
          moreRight && "pr-8",
          className
        )}
        {...props}
      >
        {children}
      </TabsPrimitive.List>
      {moreRight ? (
        // Gutter sólido con borde: el degradado anterior se pintaba ENCIMA
        // del texto de la pestaña cortada y se leía como pestañas
        // solapadas (Cartera/Mercados en móvil, auditoría 2026-12-14).
        // Con fondo opaco la pestaña termina en el borde del gutter.
        <span
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 right-0 flex w-7 items-center justify-center rounded-r-xl border-l border-gray-700/60 bg-surface-1 text-gray-400"
        >
          <ChevronRight className="h-4 w-4" />
        </span>
      ) : null}
    </div>
  )
}

function TabsTrigger({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      data-slot="tabs-trigger"
      className={cn(
        "data-[state=active]:bg-surface-2 data-[state=active]:text-teal-300 data-[state=active]:ring-1 data-[state=active]:ring-teal-500/30 data-[state=active]:shadow-xs focus-visible:border-ring focus-visible:ring-ring focus-visible:outline-ring text-muted-foreground inline-flex h-[calc(100%-1px)] min-w-fit flex-1 snap-start items-center justify-center gap-1.5 rounded-lg border border-transparent px-3 py-1.5 text-sm font-medium whitespace-nowrap transition-[color,background-color,box-shadow] hover:text-gray-200 focus-visible:ring-[3px] focus-visible:outline-1 disabled:pointer-events-none disabled:opacity-50 max-sm:min-h-11 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
        className
      )}
      {...props}
    />
  )
}

function TabsContent({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Content>) {
  return (
    <TabsPrimitive.Content
      data-slot="tabs-content"
      className={cn(
            // Sin la utilidad que anula el outline: tapaba el anillo global
            // :focus-visible y el panel (Radix le da tabIndex=0) quedaba
            // enfocado sin indicador visible (WCAG 2.2 SC 2.4.7).
            "flex-1",
            className
        )}
      {...props}
    />
  )
}

export { Tabs, TabsList, TabsTrigger, TabsContent }
