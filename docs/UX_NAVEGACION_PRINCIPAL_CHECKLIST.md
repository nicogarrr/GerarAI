# Checklist: navegación principal por hubs

Estado a 14 de diciembre de 2026, sobre `main` f856cf4c. Sin deploy: este
checklist y la reestructuración se fusionan a `main` y se verifican en el
siguiente despliegue con sesión.

## Objetivo

Siete destinos de primer nivel, en este orden: **Inicio, Cartera,
Explorar, Mercados, Investigación, Estrategia y Comunidad**. Una sola
navegación (lateral en escritorio, cajón en móvil, barra inferior de 5
pestañas), sin menú superior duplicado y sin perder ningún destino.

## Hecho en este PR

- [x] Seis hubs reales en `NAV_SECTIONS` (`lib/constants.ts`), sin títulos
  de sección (Principal/Análisis/Señales eran ruido): Inicio `/inicio`,
  Cartera `/portfolio`, Explorar `/discover`, Mercados `/mercados`,
  Investigación `/research`, Estrategia `/propicks/estrategias`.
- [x] Los 31 destinos anteriores siguen todos en el menú (6 hubs + 25
  hijos indentados); ningún href se pierde ni se duplica. Biblioteca
  sigue fuera por decisión de Nicolás (2026-12-12).
- [x] Etiquetas en español alineadas con el objetivo: Descubrir →
  Explorar (también el H1 y el título de `/discover`), Research →
  Investigación, Panorama de mercado → Mercados, Estrategias →
  Estrategia. El inglés no cambia (Discover/Research/Market
  overview/Strategies), así que `en.compact.json` no queda obsoleto.
- [x] Barra inferior móvil intacta en destinos (Inicio, Explorar,
  Watchlist, Cartera, Investigación) y un hub sin pestaña propia
  (Mercados, Estrategia) enciende la pestaña de su sección en vez de
  dejar la barra sin activo (`isNavHubActive`).
- [x] Tests actualizados: orden completo del lateral, etiquetas nuevas,
  hubs y conteo de destinos, migas y barra inferior.

## Bloqueo: Comunidad

- [ ] **Comunidad no entra todavía.** No existe ruta hub `/comunidad` en
  `main`: solo hay foro por ficha (`/research/[ticker]/foro`) y la PR
  #8652 (foro por acción) está cerrada. Enlazar «Comunidad» a Inversores
  o a una ficha prometería una sección que no existe.
- [ ] Para cerrarlo: crear la página hub de Comunidad (foro por acción
  agregado, seguir inversores según
  `docs/COMUNIDAD_FASE3_SEGUIR_INVERSORES.md`), registrarla en
  `ROUTE_CATALOG` con su hub, añadirla como séptimo hub en
  `NAV_SECTIONS` con icono propio, claves i18n es/en y regenerar
  `en.compact.json` con `node scripts/i18n-compact-en.mjs`.
- [ ] Decidir entonces si Comunidad desplaza a Watchlist en la barra
  inferior móvil (5 pestañas) o se queda solo en el cajón.

## Verificación pendiente (con sesión, tras deploy)

- [ ] Escritorio: 6 hubs visibles sin títulos de sección; hijo activo
  marca solo al hijo y el hub queda como rama.
- [ ] Móvil: cajón con los 6 hubs + Ayuda; barra inferior con activo en
  Mercados y Estrategia.
- [ ] Migas: Inicio > Mercados e Inicio > Estrategia sin niveles
  inventados.
- [ ] Restos de «Research» fuera del menú (ayuda, volver de ficha) si se
  quiere renombrar también ahí.
