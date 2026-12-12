# Bot de Telegram de avisos — activación

Estado por defecto: **apagado y fail-closed**. Sin `TELEGRAM_ENABLED=true`
y token, no se envía nada y la app funciona igual. Ningún secreto va al
repo, a logs ni a chats: el token y los secretos se ponen en el entorno
de despliegue (`.env.production` en la VM / Secure Vault para custodiarlos).

## Qué avisa

Por tipo, con opt-in individual en Ajustes → Conexiones → Telegram:
tesis rota/cambio de tesis (cita exacta → supuesto/versión →
importe/peso → enlace directo a la ficha `?view=changes#thesis-change-<id>`
para decidir), resultados (earnings), nuevo filing, insiders, shorts,
resumen diario (opcional, tipo `daily_digest`), DCA, valoración, macro,
precio y screener. Investigación, no asesoramiento financiero.

Garantías: vinculación con código de un solo uso (10 min, hash en BD,
solo chat privado, confirmación del propietario en la app; proponer un
chat no activa avisos ni revela datos), desvincular desde la app o con
`/unlink` (apaga suscripciones), silencio nocturno y techo horario por
usuario (diferir, no descartar: el outbox reintenta), claim atómico por
(alerta, canal) + 429 del proveedor honrado (sin duplicar), y un aviso
de tesis cerrado/decidido o con la misma identidad de evidencia no se
reenvía.

## Checklist de activación (propietario)

1. En Telegram, hablar con **@BotFather** → `/newbot` → nombre y usuario
   (p. ej. `GerarAI Avisos` / `gerarai_avisos_bot`). Guardar el token que
   da BotFather solo en Secure Vault; no pegarlo en chats ni en el repo.
   Opcional: `/setdescription`, `/setcommands` con `link`, `unlink`,
   `prefs`, `help`.
2. Generar dos secretos propios de ≥32 caracteres (p. ej.
   `openssl rand -hex 32`): uno para `TELEGRAM_WEBHOOK_SECRET` (webhook
   directo) y, si se usa el relay de Asistenta, `TELEGRAM_LINK_SECRET`.
3. En el entorno de despliegue del backend (nunca en el repo):
   ```ini
   TELEGRAM_ENABLED=true
   TELEGRAM_BOT_TOKEN=<token de BotFather>
   TELEGRAM_BOT_USERNAME=gerarai_avisos_bot
   TELEGRAM_WEBHOOK_SECRET=<secreto propio >=32>
   APP_URL=https://<dominio-publico>
   # Solo si se usa el relay de Asistenta en vez de webhook:
   # TELEGRAM_LINK_SECRET=<secreto compartido >=32>
   ```
   `TELEGRAM_CHAT_ID` no hace falta para avisos por usuario (solo lo usa
   la aprobación de tesis del propietario, flag aparte
   `TELEGRAM_APPROVAL_ENABLED`).
4. Elegir recepción de comandos, una de dos:
   - **Webhook (recomendado):** registrarlo una vez contra la API de
     Telegram con el token (desde la VM, sin dejar el token en historial
     compartido): `setWebhook` con `url=https://<dominio>/api/telegram/webhook`,
     `secret_token=<TELEGRAM_WEBHOOK_SECRET>`,
     `allowed_updates=["message"]`. Sin secreto configurado el endpoint
     responde 503.
   - **Polling/relay:** no registrar webhook; el bot de Asistenta firma la
     prueba de vinculación en `POST /api/telegram/link-proof`
     (HMAC `TELEGRAM_LINK_SECRET`). No mezclar: si hay webhook, Telegram
     no entrega updates por polling.
5. Desplegar (incluye migración `0176_telegram_preferences`, tabla nueva
   vacía) y verificar readiness 7/7.
6. En GerarAI → Ajustes → Conexiones → Telegram: Conectar → enviar
   `/link <código>` al bot en chat privado → Confirmar en la app →
   activar solo los tipos deseados (p. ej. tesis + resultados + resumen
   diario) → fijar silencio nocturno (p. ej. 23:00–08:00) y techo horario.
7. Prueba controlada: generar un aviso de prueba de un tipo activado y
   comprobar recepción única, enlace al recorrido y que al desvincular
   (`/unlink` o botón) dejan de llegar. Revisar `alert_deliveries`
   (canal `telegram`) si algo queda `throttled`/`not_configured`.
8. Rotación: si el token se expone, BotFather → `/revoke`, actualizar el
   entorno y re-registrar el webhook. Apagar: `TELEGRAM_ENABLED=false`
   (los avisos quedan `not_configured`, la app sigue igual).
