# Soporte y analítica RGPD para 1.000 MAU — estado y activación

Fecha: 2026-12-12. Verificado vs preparado tras flag; ningún secreto aquí.

## Soporte

Verificado en código (ya existía): centro de ayuda público `/help` con
buscador, recorridos, glosario y pestaña de contacto; correo de soporte
publicable solo si el despliegue lo aprueba
(`NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY`), sin exponer el personal.

Nuevo en esta PR:

- **Contacto público** en la pestaña Contacto de `/help` →
  `POST /api/support/feedback`, sin exigir sesión (quien tiene un problema
  de acceso es quien más necesita contactar). Con sesión manda el correo
  de la cuenta; sin sesión se exige un correo de respuesta válido y el
  mensaje se marca «no session». Tras flag `SUPPORT_FEEDBACK_ENABLED=true`
  y con SMTP configurado; sin alguna de las dos cosas responde 503
  `support_unavailable` y la UI lo dice sin inventar un correo alternativo
  no publicado. El mensaje sale por el SMTP existente al buzón de soporte
  con `replyTo` del remitente y **no se guarda en base de datos** (sin
  superficie RGPD nueva; retención = la del buzón). Anti-spam: honeypot
  (202 sin enviar), categoría de lista blanca, 10–2.000 caracteres, sin
  inyección de cabeceras, máximo 5 mensajes/día por usuario o por IP
  hasheada (nunca en claro).
- **Estado público** `/estado` (sin sesión): operativo/degradado/caído
  desde la sonda existente `/api/backend-status` (caché 5 s), enlazado
  desde Ayuda. Sin datos internos.

## Analítica agregada RGPD

Nuevo, **apagada por defecto**, sin trackers de terceros:

- Contadores diarios en Mongo (`analytics_daily`): día UTC + evento de
  lista blanca (`page_view`, `feature_used`) + bucket de ruta grueso
  (`research`, nunca el ticker ni la query). Sin userId, IP, user-agent
  ni cookies de seguimiento; campos extra en el beacon invalidan el hit.
- Retención 90 días por TTL sobre `expiresAt`. Al leer, buckets con
  menos de 5 eventos se suprimen (k-anonimato).
- Opt-out por navegador en `/security` (junto a exportar/borrar datos),
  más respeto de Global Privacy Control y Do Not Track en el beacon.
- Doble flag: el beacon solo se monta con
  `NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED=true` en build y el servidor
  solo guarda con `ANALYTICS_AGGREGATE_ENABLED=true`. Freno anti-abuso
  efímero por IP hasheada en memoria (nunca persistida).

Activación (decisión del dueño): poner ambos flags, actualizar
`/privacidad` describiendo contadores agregados, retención y opt-out, y
revisar que la base jurídica (interés legítimo con opt-out, sin datos
personales) queda documentada antes de encenderlo en producción.

## Necesita al dueño (lista corta)

- SMTP de producción confirmado (desbloquea feedback y reset de contraseña).
- Correo de soporte propio publicable (con dominio definitivo).
- Decidir encender analítica agregada y aprobar el texto de `/privacidad`.
- Plazo de respuesta de soporte que se quiera prometer (hoy: ninguno).
