# Comunidad de tesis

Tipo Substack/GitHub dentro de Comunidad (`/comunidad`):

- **Subir tu tesis** en cualquier formato que la biblioteca ya extrae
  (PDF, DOCX, EPUB, HTML, MD, TXT, XLSX, CSV). Queda en tu biblioteca como
  `own_thesis` y se publica con visibilidad **privada** (solo tú),
  **pública** (comunidad) o **de pago** (precio fijado por el autor).
- **Pago preparado, sin cobrar**: el checkout responde
  `prepared_no_charge`, no crea derechos de acceso ni llama a ningún
  proveedor. Activarlo exige cuenta de Stripe, revisión legal (fiscalidad,
  reembolsos, derechos del autor) y conectar el webhook que cree filas en
  `community_thesis_entitlements`.
- **Adoptar una tesis ajena en mi Cerebro**: copia documento y fragmentos a
  tu biblioteca como `third_party_thesis` con procedencia (autor,
  publicación, versión). Tu Cerebro personal la recupera y cita con el RAG
  habitual. Cuando el autor publica una versión nueva, la sincronización
  (pull, desde tu sesión) trae la versión y las correcciones.
- **Correcciones del Cerebro con citas**: chequeo determinista, sin inventar
  cifras. Compara el PER afirmado en la tesis con el PER calculado de la
  empresa y marca noticias materiales posteriores que pueden invalidarla.
  Cada corrección cita el fragmento exacto y la fuente que lo contradice, y
  viaja a las copias adoptadas como fragmento «Correcciones del Cerebro»
  para que el Cerebro no repita el error.

- **Social sobre tesis subidas** (no solo generadas): comentarios de
  miembros (con nombre público, borrado por quien comenta o por el autor),
  me gusta (uno por persona, reversible) y **fork** tipo GitHub: copia
  propia editable que nace privada, diverge de la original sin
  sincronización y muestra su procedencia (`forked_from_*`). Adoptar sigue
  siendo la vía que sigue las versiones del autor. De pago sin derecho:
  se puede comentar el resumen, no hacer fork.
- **Avisos al autor**: bandeja derivada en Comunidad (comentarios, me
  gusta y forks sobre tus tesis, sin escrituras cross-tenant). El aviso
  por correo o push solo sale si activas el tipo «Comentarios, me gusta y
  forks» (`community_activity`) en ese canal y el canal está configurado;
  sin opt-in no sale nada externo ni se usa el destino global de alertas.
- **Perfil inversor**: decisión de privacidad vigente — solo para miembros
  con sesión, `noindex`, y solo existe con opt-in explícito del titular.
  No hay perfil SEO público por defecto. El perfil lista las tesis
  generadas publicadas y las subidas a Comunidad públicas/de pago del
  titular (metadatos y enlace de lectura; una subida privada no sale
  ni en el perfil propio).

API: `/api/community-theses` (feed, upload, detalle, visibilidad, nueva
versión, adopt/sync/unadopt, checkout preparado, corrections/check,
`{id}/comments`, `{id}/like`, `{id}/fork`, `notifications`).
Migraciones `0189_comunidad_tesis` y `0192_comunidad_social`.
- **Comunidad no vacía sin fingir actividad**: no se publica en nombre de
  nadie ni se presenta actividad sembrada como real. El foro sin comentarios
  ofrece plantillas que rellenan el borrador editable de quien entra; el feed
  de tesis enlaza autor → perfil (seguir), ticker → foro (debatir) y
  «Comentar» desde la lista; los vacíos llevan a subir la primera tesis
  (nace privada, pública solo con opt-in) o a buscar una empresa; y con la
  comunidad tranquila se ofrece lectura real ya existente (cartas de
  inversores, conceptos e inversores referentes).
- **Seed demo etiquetado** (`data-engine/scripts/seed_community_demo.py`):
  solo para probar la comunidad con varios autores antes de que exista
  actividad real. Perfiles `demo_*`, tesis `[DEMO]`, aviso e insignia Demo
  en la UI, sin cuentas de acceso ni cartera pública, y excluido de los
  conteos de `/comunidad-de-tesis`. Tampoco cuenta dentro: sus me gusta,
  comentarios, forks y follows no suman en los contadores de cada tesis
  ni de cada perfil (los de una persona real sobre contenido demo sí), y
  en feed, descubrimiento y recientes del hub la actividad real va antes
  que la demo, que nunca la desplaza de la ventana visible. El prefijo
  `demo_` queda reservado al reclamar nombre de usuario, para que ninguna
  cuenta real salga marcada Demo ni fuera de los conteos. Es idempotente
  y se retira entero con `--cleanup --apply`.
  Sin opt-in expreso del despliegue (`COMMUNITY_DEMO_VISIBLE=1`) ese
  contenido y el de pruebas E2E (`e2e_*`, títulos/cuerpos «E2E …») no
  sale en ninguna superficie —feed, detalle por enlace directo, perfil
  directo, comentarios, foro, bandeja ni conteos— y la beta se
  presenta vacía y honesta; lo propio siempre se ve. El seed no se
  borra en silencio: sigue en la base hasta que su dueño lo limpie.
  El username es la única identidad pública (sin alias de foro aparte)
  y `demo`/`e2e` y sus prefijos no se pueden reclamar.
