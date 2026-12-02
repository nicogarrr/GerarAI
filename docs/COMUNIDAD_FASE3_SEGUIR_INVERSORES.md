# Comunidad fase 3: nombre de usuario y seguir inversores (diseno aprobado)

Fuente unica antes de este documento: la conversacion con Nico via main del
2 de diciembre de 2026. Nico decidio por audio (13:03 CET, transcrito por
main a las 13:04:10) sustituir el alias HMAC opt-in del primer boceto por un
nombre de usuario elegido por el propio usuario al crear la cuenta. El
diseno corregido se envio a las 13:04:25 CET y Nico lo aprobo a las
13:04:31 CET ("Diseno aprobado. PR 1 (signup + perfil) tras /moderacion.").

## Diseno aprobado (texto integro, 13:04:25 CET)

Fase 3 corregida (nombre elegido por el usuario) en 8 lineas:
1. Signup: campo "nombre de usuario" junto a correo y contrasena (better-auth username); obligatorio en cuentas nuevas, unico en DB (indice unico; carrera de registros -> 409 con mensaje).
2. Validacion en backend (y mismo aviso en el form): 3-20 chars, solo [a-z0-9_], sin @ ni pinta de email, lista corta de reservados (admin, soporte, gerarai, moderador...) y ofensivos basicos es/en.
3. Cuentas existentes: eligen nombre la primera vez que comentan o votan (dialogo inline) o en ajustes; hasta entonces comentan con el seudonimo por empresa actual.
4. Editable en perfil con limite: 1 cambio cada 30 dias; solo se guarda el nombre actual, sin historial.
5. Comentarios nuevos muestran el nombre elegido; los ya publicados con seudonimo no se tocan.
6. Seguir inversores sobre ese nombre unico: boton seguir en comentarios, tabla follows (unico por par), comentarios de seguidos marcados; sin notificaciones (coste 0).
7. Privacidad: el nombre enlaza tus comentarios entre empresas y lleva la marca "con posicion"; aviso claro en el formulario; nunca nombre real por defecto ni sugerido; se puede volver al seudonimo, lo que borra los follows.
8. Moderacion como hoy (reportes + cola del propietario); reporte a nivel de usuario reusa el mismo pipeline. Export de privacidad incluye el username solo del propio tenant.

## Tamano estimado del PR 1 (texto integro del mismo mensaje)

Tamano del PR 1(signup + perfil better-auth, sin comentarios ni follows): backend (migracion con indice unico, campo en cuenta, endpoint de disponibilidad/edicion con limite de 30 dias, validacion, export de privacidad) + front (campo en signup, ajustes, flujo "elige tu nombre" al primer voto/comentario) + tests de ambos lados: estimado 600-900 lineas con tests, 1 PR mediano. Empiezo por ahi cuando cierre /moderacion (en curso, con su ruta en ROUTE_CATALOG).

## Condiciones puestas en la aprobacion (13:04:31 CET)

- Tests de que un registro sin username en cuentas viejas no se rompe, de
  la carrera 409 y de que el login existente no cambia.
- Migracion encadenada tras 0144, sin tocar datos existentes.
- Auditor con SHA y mutantes.
- La ruta /moderacion registrada en ROUTE_CATALOG (vigente de antes).

## Estado a 2 de diciembre de 2026

- Lineas 1-5 (signup/perfil, validacion, cuentas viejas eligen al comentar
  o votar, edicion, comentarios con nombre congelado): implementadas y
  mergeadas en la serie #6249, #6268, #6270, #6346, #6353 y #6358.
- Linea 6 (seguir inversores): pendiente; este documento la precede.
- Linea 7 (privacidad): el aviso en el formulario va con la serie
  username; "volver al seudonimo borra los follows" llega con la linea 6.
- Linea 8 (moderacion): verificado el 2 de diciembre de 2026. El reporte a
  nivel de usuario NO esta implementado: `report_comment` solo acepta
  comentarios y `ThesisCommentReport` no tiene objetivo usuario; reusar el
  pipeline para usuarios es trabajo nuevo. El export de privacidad
  (`privacy_service.export_account`) ya incluye `thesis_comments` con
  `author_username` acotado al propio tenant; el username de cuenta vive en
  better-auth, fuera del export del backend.
