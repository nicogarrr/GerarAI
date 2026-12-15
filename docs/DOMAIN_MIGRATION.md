# Migracion a dominio propio (gerarai.es) — runbook y rollback

Estado: **ejecutado el 2026-12-15** (pasos 1-3): `gerarai.es`
registrado por el titular en IONOS (DNS en IONOS: apex A a la VM,
`www` CNAME al legacy), Caddy sirve `gerarai.es`, `www.gerarai.es` y
`gerarai.duckdns.org` con TLS Let's Encrypt, y el canonico
(`NEXT_PUBLIC_SITE_URL`/`BETTER_AUTH_URL`) es `https://gerarai.es`.
Convivencia (paso 4) en curso: el legacy sigue sirviendo la app y
Better Auth acepta login desde los tres hosts (`trustedOrigins` desde
`SITE_TRUSTED_HOSTS`); las sesiones DuckDNS no viajan al `.es`
(re-login con la misma contrasena). Pendiente: redireccion legacy
(paso 5, tras la convivencia), correo en el dominio y Search Console.
El frontend sigue en la VM Oracle detras de Caddy.

Dominios previstos: `gerarai.es` principal (DonDominio, 6,95 EUR/ano
registro = renovacion, sin IVA, consultado 2026-12-12) y `gerarai.eu`
defensivo (DonDominio: registro en oferta 4,95 EUR, renovacion
8,45 EUR/ano sin IVA, consultado 2026-12-12) con 301 al `.es`.
Disponibilidad/precio no premium: a confirmar en el buscador del
registrador en el momento de comprar.

## Que ya esta en codigo (esta PR)

- `lib/config/site.ts`: `trustedSiteHosts()` construye los hosts de
  confianza desde el entorno (`NEXT_PUBLIC_SITE_URL`, `BETTER_AUTH_URL`,
  `SITE_TRUSTED_HOSTS`) + legacy DuckDNS siempre. `siteUrl()` /
  `metadataBaseUrl()` ya salian del entorno (canonical, sitemap, robots).
- `app/(root)/calendar/suscripcion/page.tsx`: usa `trustedSiteHosts()`
  en vez del host fijo; enlaces de feed ya emitidos siguen validos.
- `infra/caddy/Caddyfile`: bloque frontend parametrizado
  `{$FRONTEND_DOMAIN:gerarai.duckdns.org}`; admite lista separada por
  comas para servir dominio nuevo + legacy a la vez. TLS automatico
  Let's Encrypt por nombre, como hoy.
- `docker-compose.prod.yml`: pasa `FRONTEND_DOMAIN` a Caddy con el
  legacy como defecto. `docker.env.example` documenta las variables.
- Manifest PWA con rutas relativas (`id/start_url/scope: '/'`): no se
  toca, pero la PWA instalada desde DuckDNS no se traslada (otro
  origen): hay que reinstalar desde el dominio nuevo.

## Secuencia (sin ventana de caida)

1. **Registro y DNS** (titular): registrar `.es` + `.eu` con renovacion
   automatica y 2FA en el registrador. Zona en Cloudflare Free
   (nameservers delegados) o DNS del registrador; registros:
   - `gerarai.es` A/AAAA -> IP de la VM (proxied si Cloudflare; rutas
     autenticadas/API en bypass de cache, nunca cachear HTML con
     sesion; configurar IP real `CF-Connecting-IP`/rangos de confianza
     en Caddy para rate-limit y logs).
   - `www.gerarai.es` -> 301 al apex (un solo canonico: el apex).
   - `gerarai.eu` y `www.gerarai.eu` -> 301 a `https://gerarai.es`
     conservando ruta (regla de redireccion del registrador/Cloudflare;
     no necesita llegar a la VM).
   - TTL 300 s la primera semana. DNSSEC si el registrador lo soporta.
   - Correo (antes de publicar direcciones): MX del buzon elegido,
     un unico TXT SPF con todos los includes, DKIM por proveedor,
     DMARC `_dmarc` empezando `p=none` y subiendo a
     `quarantine`/`reject` tras verificar firma de todo el correo
     legitimo. Transaccional desde subdominio (`envios.gerarai.es`)
     para aislar reputacion; dominio nuevo sin reputacion: calentar
     con poco volumen a direcciones conocidas.
2. **Origen listo antes de anunciar**: en `.env.production`:
   `FRONTEND_DOMAIN=gerarai.es, www.gerarai.es, gerarai.duckdns.org`,
   `SITE_TRUSTED_HOSTS=gerarai.es,www.gerarai.es,gerarai.duckdns.org`.
   Recrear solo Caddy; verificar certificado Let's Encrypt del nombre
   nuevo y que la app responde en ambos origenes. Todavia NO cambiar
   `NEXT_PUBLIC_SITE_URL`/`BETTER_AUTH_URL`/`CORS_ORIGINS`/`APP_URL`.
3. **Corte de canonico**: `NEXT_PUBLIC_SITE_URL=https://gerarai.es`,
   `BETTER_AUTH_URL=https://gerarai.es`, `CORS_ORIGINS` con el origen
   nuevo y el legacy durante la transicion, `APP_URL=https://gerarai.es`
   (CTA de correo), `NEXT_PUBLIC_SUPPORT_EMAIL` y remitente SMTP al
   dominio nuevo. Redeploy y verificar en el dominio nuevo: login,
   reset de contrasena (enlace y cabeceras SPF/DKIM/DMARC del correo
   recibido), feed de calendario, PWA instalable, sitemap/robots/
   canonical al `.es`.
4. **Sesiones: re-login inevitable, hay que decirlo.** Las cookies son
   del host DuckDNS (sufijo publico: ni compartir entre subdominios) y
   no viajan a `gerarai.es`. No migrar sesion con tokens en URL de
   redireccion (credenciales en logs/historial). Mitigacion: aviso en
   la app y por correo unos dias antes («entras en gerarai.es con tu
   misma contrasena») y convivencia 1-2 semanas sirviendo la app en
   ambos origenes.
5. **Redireccion legacy ruta a ruta** (tras la convivencia): sacar
   `gerarai.duckdns.org` de `FRONTEND_DOMAIN` y anadir en el Caddyfile
   un bloque propio (no redirigir POST de API/webhooks: deben seguir
   respondiendo o fallar visible, nunca un 301 que el cliente convierta
   en GET; confirmar antes callbacks configurados fuera del repo):

   ```caddyfile
   gerarai.duckdns.org {
       @lectura method GET HEAD
       redir @lectura https://gerarai.es{uri} permanent
       respond "GerarAI se ha mudado a https://gerarai.es" 410
   }
   ```

   `{uri}` conserva path y query (enlaces de correo y de feed de
   calendario ya emitidos siguen funcionando). Mantener la redireccion
   al menos un ano; DuckDNS es gratis, no borrar el subdominio.
6. **Cierre**: Search Console del dominio nuevo; actualizar README,
   `THIRD_PARTY_NOTICES.md` (URL del servicio desplegado: la oferta de
   codigo AGPL debe apuntar al dominio vivo) y runbooks con DuckDNS.

## Rollback

- Antes del paso 5: revertir `.env.production` a los valores DuckDNS
  (`FRONTEND_DOMAIN` sin definir, `NEXT_PUBLIC_SITE_URL`/
  `BETTER_AUTH_URL`/`APP_URL` al legacy, `CORS_ORIGINS` como estaba) y
  recrear Caddy/frontend. Los usuarios que ya entraron en el `.es`
  vuelven a hacer login en DuckDNS; no se pierde ningun dato (misma
  BD, mismos tenants).
- Despues del paso 5: quitar el bloque de redireccion y volver a
  incluir `gerarai.duckdns.org` en `FRONTEND_DOMAIN`. El 301 permanente
  puede quedar cacheado en navegadores que ya lo siguieron: por eso la
  convivencia del paso 4 va antes y dura 1-2 semanas.
- DNS: con TTL 300 s, cualquier cambio de registro propaga en minutos.

## Solo el titular puede hacer

1. Cuenta DonDominio (y Cloudflare si se usa) con 2FA; comprobar que
   `gerarai.es` y `gerarai.eu` estan libres y a precio estandar (no
   premium) y pagarlos con renovacion automatica (el `.es` da solo
   ~10 dias de gracia tras caducar; valorar 2-3 anos por adelantado).
2. Buzon de correo si se quiere desde el dia uno (DonDominio Mail
   10 EUR/ano sin IVA, consultado 2026-12-12) y proveedor transaccional.
3. Bucket externo de backups + credenciales por canal seguro (riesgo
   operativo n.1, independiente del dominio).
