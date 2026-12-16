# Seguridad para 1.000 MAU — estado y pasos de activación

Fecha: 2026-12-12. Este documento separa lo **verificado en código** de lo
**preparado tras flag** y de lo que **necesita decisión/credenciales del
dueño**. Ningún valor de secreto aparece aquí.

## Verificado en código (main)

- **2FA TOTP** con códigos de respaldo (plugin `twoFactor` de Better Auth,
  issuer `GerarAI`), alta/baja con contraseña en `/security`, paso TOTP en
  el acceso y limpieza de residuos (`twoFactor`/`verification`) al borrar
  la cuenta. Cupo estricto propio en `/two-factor/*` (5/min por IP) y en
  `/sign-in/username` (3/10 s, como el integrado de email). Cookie 2FA
  temporal: `better-auth.two_factor` en HTTP local y, por defecto,
  `__Secure-better-auth.two_factor` en HTTPS (TTL temporal 600 s por
  defecto); mientras el desafío está pendiente no se entrega un
  `session_token` activo. Contrato: `nextCookies()` el último plugin de
  `auth.ts`, verificado por
  `scripts/sign-in-two-factor-redirect-guard.test.ts` con better-auth real.
  Comprobado verde en main 0d9698f (16-dic-2026).
- **Sesiones y dispositivos**: lista con dispositivo/IP/última actividad,
  revocación individual y de las demás sesiones sin exponer el token al
  navegador (`lib/actions/sessions.actions.ts`). Política explícita:
  caducidad 7 días, renovación 24 h, sin `cookieCache` para que revocar
  surta efecto en la siguiente petición.
- **Rate limit/abuso**: contadores de Better Auth en Mongo compartido (no
  por instancia), freno por cuenta al credential stuffing, puerta de alta
  con aprobación y límites en reset/cambio de contraseña/borrado.
- **Cabeceras**: CSP con nonce por petición y `strict-dynamic`
  (`lib/security/csp.ts`), HSTS con preload, `X-Frame-Options`,
  `nosniff`, `Referrer-Policy`, `Permissions-Policy` restrictiva y
  `Cross-Origin-Opener-Policy` (`next.config.ts`).
- **Secretos**: plantillas `.env*.example` con placeholders que el arranque
  rechaza en producción (frontend y backend); `BETTER_AUTH_SECRET` ≥32 y
  distinto de `RESEARCH_AUTH_SECRET`. Nunca se imprimen valores en logs
  de auditoría.
- **Reporte responsable**: `/.well-known/security.txt` (RFC 9116) hacia el
  advisory privado de GitHub; el correo solo se publica si el despliegue
  aprueba uno con `NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY`.
- **Dependencias**: Dependabot con cooldown de una semana, CodeQL,
  Semgrep, gitleaks y SBOM en CI. `npm audit` no se pudo ejecutar desde
  el entorno de agentes (el registro devuelve 403 por política); la
  auditoría de vulnerabilidades se apoya en Dependabot/CI hasta que el
  dueño la corra en un entorno con acceso al registro.

## Passkeys: preparado, no activado (decisión del dueño)

No es viable encender passkeys hoy sin dos cosas que no son código:

1. **Dominio definitivo.** WebAuthn liga la credencial al RP ID (el
   dominio). Crear passkeys sobre el dominio actual y migrar después
   invalida todas las credenciales registradas. Primero dominio, luego
   passkeys.
2. **Dependencia nueva.** En Better Auth 1.7 el plugin vive en el paquete
   `@better-auth/passkey` (no está en `package.json`); añadirlo exige
   actualizar el lockfile y revisar la cadena de suministro.

Plan de activación cuando exista dominio (tras flag `PASSKEYS_ENABLED`,
apagado por defecto):

1. `npm i @better-auth/passkey` en la versión alineada con `better-auth`.
2. Plugin con `rpID` = dominio definitivo y `rpName: 'GerarAI'`; origen
   desde `BETTER_AUTH_URL` (https obligatorio).
3. UI en `/security` (registrar/listar/borrar passkey) y acceso con
   passkey como alternativa, manteniendo TOTP como segundo factor.
4. RGPD: la colección `passkey` entra en export y en borrado/residuos
   (mismo tratamiento que `twoFactor` en `account-residue.ts`) antes de
   encender el flag.
5. Rate limit propio para los endpoints de ceremonia WebAuthn.

## Necesita al dueño (lista corta)

- Confirmar que producción no copió nunca los secretos de plantilla y que
  `BETTER_AUTH_URL` es la URL https real (heredado de oleada 2/A24).
- Dominio definitivo (desbloquea passkeys y correo de soporte propio).
- Correo de soporte publicable (`NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY`) si se
  quiere publicar uno distinto del personal.
- Rotación de claves internas Garage+Redis y copia externa de backups
  (ops, ventana ya propuesta; fuera de este frente).
