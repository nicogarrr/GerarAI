# Reglas de frontend profesional de GerarAI

Kit ya instalado (no añadir otro): **shadcn/ui** (`components.json`, estilo
new-york) sobre **Radix** (dialog, popover, select, tabs, tooltip…), **CVA**
para variantes, **lucide-react** como único set de iconos y Tailwind v4 con
tokens en `app/globals.css`. Las reglas de abajo adaptan las
[Vercel Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines)
y WCAG 2.2 AA a este producto; lo que ya fija un guard en
`tests/unit/design-system/` manda sobre este documento.

## Ruido fuera (la regla que más se incumple)

- Una pantalla = una decisión. Un solo CTA primario por vista; el resto,
  secundario o enlace de texto.
- Nada de bloques amarillos de aviso ni disclaimers en el flujo: la
  explicación legal/metodológica va tras la viñeta **(i)** (`InfoTip`) junto
  al título. Solo se pinta en la página lo que cambia una decisión.
- Sin «N/D», «sin datos» ni «no evaluable» ocupando tarjetas: si falta un
  dato, se infiere con supuestos a la vista o la tarjeta no se pinta.
- Copy profesional: sin «sin humo», «sin inventarse» ni coletillas de ese
  tipo. Datos reales; lo inferido por un LLM sobre datos reales se etiqueta
  como inferido, sin proclamarlo.
- Navegación única (lateral por hubs), sin duplicar menús ni bloques entre
  pantallas. Estados vacíos cortos, nunca una pantalla entera de vacío.

## Tokens y componentes

- Colores, radios, espaciado y tipografía salen de los tokens semánticos de
  `globals.css` (`surface-1`, `text-bad`, `p-card`…), nunca hex sueltos ni
  valores arbitrarios (`p-[13px]`, `bg-[#111]`).
- Primitivas de `components/ui/` (shadcn/Radix) antes que HTML crudo con
  clases a mano; iconos solo de lucide, nunca emoji como icono.
- Suelo de lectura 13 px (`text-xs`), cuerpo 14–16 px, la cifra manda.
  Cifras comparables siempre con `tabular-nums`.
- Superficies en tres niveles (`surface-0/1/2`), borde 1 px y sombra
  discreta; nada de brillos ni sombras enormes.

## Interacción y accesibilidad

- Todo operable con teclado; foco visible con `:focus-visible`, nunca
  tapado por header ni barra inferior (scroll-padding ya lo garantiza).
- Objetivo táctil ≥44 px con puntero grueso; inputs ≥16 px en táctil para
  que iOS no haga zoom. `touch-action: manipulation` en controles.
- Botón solo-icono ⇒ `aria-label`. Control de formulario ⇒ `<label>` o
  `aria-label`, con `autocomplete`/`name`/`inputmode` correctos. Nunca
  bloquear pegar.
- Enlaces de navegación son `<a>`/`<Link>` (Cmd+clic funciona); el estado
  (filtros, pestañas, paginación) vive en la URL.
- Errores en línea junto al campo y foco al primer error; botón en carga
  mantiene su etiqueta con spinner.
- Atajos globales: Ctrl+K busca (acciones y destinos) y Ctrl+B / Cmd+B
  pliega el lateral. Un atajo global nunca dispara escribiendo en un campo.

## Movimiento y rendimiento

- Nunca `transition: all`: se listan las propiedades (color, opacidad,
  transform). Animar solo `transform`/`opacity`; honrar
  `prefers-reduced-motion` (red global en `globals.css`).
- Esqueletos que imitan la forma final (sin saltos de layout); si la carga
  es rápida, sin parpadeo de spinner.
- Overlays (dialog, popover, menú, select) con `overscroll-behavior:
  contain`; gestos siempre con alternativa de toque/teclado.
- Cada superficie con datos diseña sus cuatro estados: carga, vacío, error
  y éxito.

## Kits externos evaluados (2026-12-14)

Dos bases open source revisadas como referencia de patrones, no como
plantilla a copiar encima: son dashboards de administración genéricos y
GerarAI ya tiene el mismo kit (shadcn/ui) con la navegación, el buscador
Ctrl+K con destinos, los estados y los esqueletos por ruta resueltos.

- **satnaing/shadcn-admin** (MIT, Vite + TanStack Router): referencia de
  shell —sidebar colapsable con estado persistido, paleta de comandos
  generada desde la navegación, tablas con toolbar—. Adoptado su atajo
  Ctrl+B / Cmd+B para plegar el lateral. Descartado: su stack (Vite y
  TanStack Router frente a Next), el soporte RTL (sin idiomas RTL en el
  producto) y sus páginas de ejemplo.
- **Kiranism/next-shadcn-dashboard-starter** (MIT, Next.js 16): referencia
  de datos —tablas con búsqueda/filtros/paginación sincronizados con la
  URL, `loading`/`error` por sección, formularios con validación—.
  Esos patrones ya viven en GerarAI (estado en URL, `loading.tsx` por
  ruta, guards de diseño). Descartado: Clerk (auth y billing propios),
  Base UI frente a Radix, multi-tema y sus páginas demo (kanban, chat).

Regla que sale de la evaluación: de un kit externo se adoptan patrones
sueltos con test, nunca su estructura ni sus dependencias.

## Antes de abrir la PR

Recorrer la pantalla en escritorio y a 390 px buscando duplicados, texto
pequeño, bloques amarillos y vacíos; comprobar que la misma cifra vale lo
mismo en Inicio, Cartera y ficha. Gates: `npm run lint`,
`npm run typecheck` y los guards de `tests/unit/design-system/`.
