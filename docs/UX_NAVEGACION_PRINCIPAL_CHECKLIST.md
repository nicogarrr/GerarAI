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

## Comunidad (cerrado sin deploy)

- [x] **Comunidad entra como séptimo hub.** Existe la ruta hub
  `/comunidad`: agrega el último comentario visible del foro de cada
  cotizada de tu watchlist (hasta 8, con actividad primero) y salta a
  cualquier foro por ticker. No hay feed global: el motor no lo ofrece
  y no se inventa. El foro por ficha (`/research/[ticker]/foro`, PR
  #8661) enlaza de vuelta al hub.
- [x] Registrada en `ROUTE_CATALOG` con hub `/comunidad`, séptimo hub
  en `NAV_SECTIONS` con icono propio (MessagesSquare), claves i18n
  es/en (`nav.items.comunidad`, `research.forum.hub*`) y
  `en.compact.json` regenerado con el mismo algoritmo posicional.
- [ ] Seguir inversores (línea 6 de
  `docs/COMUNIDAD_FASE3_SEGUIR_INVERSORES.md`) sigue pendiente: no
  forma parte de este hub.
- [ ] Decidir si Comunidad desplaza a Watchlist en la barra inferior
  móvil (5 pestañas) o se queda solo en el cajón. Hoy: solo cajón y
  lateral, barra inferior intacta.

## Verificación pendiente (con sesión, tras deploy)

- [ ] Escritorio: 7 hubs visibles sin títulos de sección; hijo activo
  marca solo al hijo y el hub queda como rama.
- [ ] Móvil: cajón con los 7 hubs + Ayuda; barra inferior con activo en
  Mercados y Estrategia.
- [ ] Migas: Inicio > Mercados e Inicio > Estrategia sin niveles
  inventados.
- [ ] Restos de «Research» fuera del menú (ayuda, volver de ficha) si se
  quiere renombrar también ahí.

- [ ] Comunidad con sesión: hub carga la actividad de la watchlist,
  el salto por ticker abre su foro y el foro enlaza de vuelta.
