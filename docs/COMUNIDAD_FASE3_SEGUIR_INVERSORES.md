# Comunidad fase 3: nombre de usuario y seguir inversores

Procedencia: decidido por Nico en principio (nota de voz del 2-dic-2026,
13:03:45 CET): el usuario elige su nombre de usuario al crear la cuenta, en
vez del alias HMAC opt-in del primer boceto. El detalle (las 8 lineas de
abajo y el tamano del PR 1) lo propuso Main a las 13:04:25 CET, sin
confirmacion explicita de Nico del detalle. La transcripcion de la decision
de Nico llego por Main a las 13:04:01 CET ("Nico decide (audio 13:03): en
vez del alias HMAC opt-in, el usuario elige su nombre de usuario al crear
la cuenta (junto a correo y contrasena)...").

Este documento registra la propuesta tal cual se transmite en la
conversacion; no es un diseno ratificado por Nico linea a linea.

## Detalle propuesto por Main (texto integro, 13:04:25 CET)

Fase 3 corregida (nombre elegido por el usuario) en 8 lineas:
1. Signup: campo "nombre de usuario" junto a correo y contrasena (better-auth username); obligatorio en cuentas nuevas, unico en DB (indice unico; carrera de registros -> 409 con mensaje).
2. Validacion en backend (y mismo aviso en el form): 3-20 chars, solo [a-z0-9_], sin @ ni pinta de email, lista corta de reservados (admin, soporte, gerarai, moderador...) y ofensivos basicos es/en.
3. Cuentas existentes: eligen nombre la primera vez que comentan o votan (dialogo inline) o en ajustes; hasta entonces comentan con el seudonimo por empresa actual.
4. Editable en perfil con limite: 1 cambio cada 30 dias; solo se guarda el nombre actual, sin historial.
5. Comentarios nuevos muestran el nombre elegido; los ya publicados con seudonimo no se tocan.
6. Seguir inversores sobre ese nombre unico: boton seguir en comentarios, tabla follows (unico por par), comentarios de seguidos marcados; sin notificaciones (coste 0).
7. Privacidad: el nombre enlaza tus comentarios entre empresas y lleva la marca "con posicion"; aviso claro en el formulario; nunca nombre real por defecto ni sugerido; se puede volver al seudonimo, lo que borra los follows.
8. Moderacion como hoy (reportes + cola del propietario); reporte a nivel de usuario reusa el mismo pipeline. Export de privacidad incluye el username solo del propio tenant.

## Tamano estimado del PR 1 (texto integro del mismo mensaje de Main)

Tamano del PR 1(signup + perfil better-auth, sin comentarios ni follows): backend (migracion con indice unico, campo en cuenta, endpoint de disponibilidad/edicion con limite de 30 dias, validacion, export de privacidad) + front (campo en signup, ajustes, flujo "elige tu nombre" al primer voto/comentario) + tests de ambos lados: estimado 600-900 lineas con tests, 1 PR mediano. Empiezo por ahi cuando cierre /moderacion (en curso, con su ruta en ROUTE_CATALOG).

## Condiciones transmitidas por Main (13:04:31 CET)

Las tres primeras llegaron en el mensaje de Main que acompano a la palabra
"Diseno aprobado" (sin que conste confirmacion explicita de Nico de ese
mensaje); la cuarta es una instruccion vigente de Main (13:04:01).

- Tests de que un registro sin username en cuentas viejas no se rompe, de
  la carrera 409 y de que el login existente no cambia.
- Migracion encadenada tras 0144, sin tocar datos existentes.
- Auditor con SHA y mutantes.
- (De Main) La ruta /moderacion registrada en ROUTE_CATALOG.

## Estado a 2 de diciembre de 2026 (numeros de PR verificados en git log)

- Lineas 1-5: implementadas y mergeadas a traves del flujo normal de PR +
  auditor: #6249 (nombre en alta y ajustes, PR 1), #6268 (hook del username
  no resella cooldown), #6270 (comentar exige nombre publico; flujo guiado
  para cuentas antiguas), #6346 (backend exige nombre firmado, PR 3), #6353
  (comentarios muestran el nombre congelado, PR 4) y #6358 (duplicate-key
  del username => USERNAME_IS_ALREADY_TAKEN).
- Linea 6 (seguir inversores): pendiente; este documento la precede.
- Linea 7 (privacidad): el aviso en el formulario va con la serie username;
  "volver al seudonimo borra los follows" llega con la linea 6.
- Linea 8 (moderacion): verificado el 2 de diciembre de 2026. El reporte a
  nivel de usuario NO esta implementado: `report_comment` solo acepta
  comentarios y `ThesisCommentReport` no tiene objetivo usuario; reusar el
  pipeline para usuarios es trabajo nuevo. El export de privacidad
  (`privacy_service.export_account`) ya incluye `thesis_comments` con
  `author_username` acotado al propio tenant; el username de cuenta vive en
  better-auth, fuera del export del backend.
