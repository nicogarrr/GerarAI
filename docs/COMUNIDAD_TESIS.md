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

API: `/api/community-theses` (feed, upload, detalle, visibilidad, nueva
versión, adopt/sync/unadopt, checkout preparado, corrections/check).
Migración `0189_comunidad_tesis`.
