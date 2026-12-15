# Dominio propio (gerarai.es) — estado, operacion y rollback

Estado: **ejecutado el 2026-12-15**. `https://gerarai.es` es el
canonico publico de GerarAI.

- Registro y DNS en IONOS (titular: Nicolas). Apex `gerarai.es` con
  registro A a la IP publica de la VM Oracle; `www.gerarai.es` como
  alias de la misma app. IONOS no ofrece ALIAS/ANAME para el apex:
  si la IP publica de produccion cambia, hay que actualizar ese A.
- Caddy sirve `gerarai.es` y `www.gerarai.es` con TLS Let's Encrypt
  automatico (`FRONTEND_DOMAIN` en `.env.production`; sin la variable,
  el Caddyfile y el compose caen al canonico `gerarai.es`).
- Canonico en el entorno de produccion:
  `NEXT_PUBLIC_SITE_URL=https://gerarai.es`,
  `BETTER_AUTH_URL=https://gerarai.es`, `APP_URL=https://gerarai.es`.
  Canonical, sitemap, robots y Open Graph salen de `siteUrl()` /
  `metadataBaseUrl()` (`lib/config/site.ts`), cuyo suelo en produccion
  sin variables es tambien `https://gerarai.es`.
- Hosts de confianza: el canonico siempre, mas los alias declarados en
  `SITE_TRUSTED_HOSTS` (p. ej. `www.gerarai.es`). Ningun alias va
  hardcodeado en el repo: si una instalacion sirve un host extra, lo
  declara en su entorno y en `FRONTEND_DOMAIN`, y Better Auth lo acepta
  via `trustedSiteOrigins()`. Las cookies son por host: entrar por un
  alias puede pedir re-login con la misma contrasena; no se migran
  sesiones con tokens en URL de redireccion.
- PWA: manifest con rutas relativas (`id/start_url/scope: '/'`). Una
  PWA instalada desde otro origen no se traslada: hay que reinstalarla
  desde `gerarai.es`.

## Si se anade o retira un alias

1. DNS del alias apuntando a la VM (A al apex o CNAME segun el caso).
2. Anadirlo a `FRONTEND_DOMAIN` y a `SITE_TRUSTED_HOSTS` en el
   `.env.production` de la VM; recrear solo Caddy y el frontend.
3. Verificar certificado y login en el alias, y que el canonico sigue
   siendo `https://gerarai.es` en canonical/sitemap/robots.
4. Para retirarlo, el camino inverso. Si el alias tenia enlaces vivos
   (correo, feed de calendario), dejar antes un bloque Caddy propio que
   redirija solo GET/HEAD ruta a ruta a `https://gerarai.es{uri}` y
   responda 410 al resto (nunca redirigir POST de API/webhooks: un 301
   puede convertirse en GET). Mantener esa redireccion al menos un ano.

## Rollback del canonico

Revertir en `.env.production` `NEXT_PUBLIC_SITE_URL`, `BETTER_AUTH_URL`
y `APP_URL` al origen anterior y recrear frontend/Caddy. No se pierde
ningun dato: misma BD, mismos tenants; solo puede tocar re-login en el
origen restaurado.

## Pendiente (titular)

- Correo en el dominio: MX, un unico TXT SPF, DKIM por proveedor y
  DMARC `_dmarc` empezando en `p=none`. Transaccional desde subdominio
  para aislar reputacion.
- Search Console del dominio.
- Renovacion automatica y 2FA en IONOS; valorar varios anos por
  adelantado (el `.es` da poco margen tras caducar).
- Bucket externo de backups + credenciales por canal seguro (riesgo
  operativo n.1, independiente del dominio).
