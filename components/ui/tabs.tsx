"use client"

import * as React from "react"
import * as TabsPrimitive from "@radix-ui/react-tabs"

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

  // Traer la activa a la vista solo al montar, al cambiar de pestaña o al
  // cambiar el ancho; nunca al desplazar, o la tira pelea con el dedo del
  // usuario y las demás pestañas parecen solapadas/inalcanzables (Cartera,
  // 8 pestañas en móvil). Sin gutter ni flecha superpuestos: tapaban el
  // texto de la pestaña cortada y se leían como solape; el indicio de que
  // queda más contenido es la propia pestaña cortada y la barra de scroll.
  const scrollActiveIntoView = React.useCallback(() => {
    const el = listRef.current
    if (!el) return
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
  }, [])

  React.useEffect(() => {
    scrollActiveIntoView()
    const el = listRef.current
    if (!el) return
    const ro = new ResizeObserver(scrollActiveIntoView)
    ro.observe(el)
    const mo = new MutationObserver(scrollActiveIntoView)
    mo.observe(el, { attributes: true, attributeFilter: ["data-state"], subtree: true })
    return () => {
      ro.disconnect()
      mo.disconnect()
    }
  }, [scrollActiveIntoView])

  return (
    <div className="relative w-full min-w-0 max-w-full">
      <TabsPrimitive.List
        ref={listRef}
        data-slot="tabs-list"
        className={cn(
          // Sin snap: el ajuste por proximidad dejaba la pestaña a medio
          // cortar contra el borde y el texto se leía solapado en móvil.
          "scroll-affordance-x flex h-auto w-full max-w-full scroll-px-2 flex-nowrap items-center justify-start gap-1 overflow-x-auto rounded-xl border border-gray-700/60 bg-surface-1 p-1 text-muted-foreground",
          className
        )}
        {...props}
      >
        {children}
      </TabsPrimitive.List>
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
        "focus-visible:ring-inset data-[state=active]:bg-surface-2 data-[state=active]:text-teal-300 data-[state=active]:ring-1 data-[state=active]:ring-teal-500/30 data-[state=active]:shadow-xs focus-visible:border-ring focus-visible:ring-ring focus-visible:outline-ring text-muted-foreground inline-flex h-[calc(100%-1px)] min-w-fit flex-none shrink-0 items-center sm:flex-1 justify-center gap-1.5 rounded-lg border border-transparent px-3 py-1.5 text-sm font-medium whitespace-nowrap transition-[color,background-color,box-shadow] hover:text-gray-200 focus-visible:ring-[3px] focus-visible:outline-1 disabled:pointer-events-none disabled:opacity-50 max-sm:min-h-11 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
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
