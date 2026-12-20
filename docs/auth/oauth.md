# Inicio de sesión con Google, Apple y GitHub

Better Auth (`lib/better-auth/auth.ts` + `lib/better-auth/oauth.ts`). Cada
proveedor solo se registra —y su botón solo aparece en `/sign-in` y
`/sign-up`— si sus credenciales están completas en el entorno del
frontend. Sin credenciales no hay botón muerto: la app sigue igual que
antes.

## Estado actual (2026-12-15)

El código está fusionado y en producción el comportamiento es seguro por
defecto: **ningún botón OAuth aparece hasta que las credenciales completas
de ese proveedor estén en el entorno del frontend** (id + secreto; en Apple,
además la clave). Sin secreto no hay botón muerto ni cuenta a medias.

- **Google**: cliente OAuth web creado en el proyecto `gerarai-517814`.
  La app sigue en modo **Testing** (solo entran los test users dados de
  alta) y el client secret **no** está cargado en el servidor, así que el
  botón de Google todavía no se pinta.
- **GitHub**: OAuth App creada con homepage `https://gerarai.es` y callback
  `https://gerarai.es/api/auth/callback/github`. Falta generar el client
  secret y cargarlo; sin él, el botón de GitHub no se pinta.
- **Apple**: fuera por decisión de Nicolás (requiere Apple Developer de
  pago). No se crea Services ID ni se paga la membresía sin una orden
  nueva; el código queda preparado y sin botón.

### Pendiente exacto de Nicolás (secretos nunca por chat)

Los secretos no se pegan en ningún chat ni en el repo: se escriben
directamente en el `.env` del frontend en el servidor (permisos 600) o se
entregan por el canal seguro de credenciales para que se carguen sin
exponerlos.

1. **Google Cloud Console** (proyecto `gerarai-517814`) → Google Auth
   Platform → Clients → cliente web de GerarAI: copiar Client ID y Client
   secret a `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` del servidor.
   Mientras la app siga en Testing, añadir como test users los emails que
   vayan a probar; para abrirlo a cualquiera, completar Branding
   (dominio `gerarai.es`, privacidad y términos) y publicar la app
   («In production»).
2. **GitHub** → Settings → Developer settings → OAuth Apps → GerarAI →
   «Generate a new client secret»: copiar Client ID y el secreto recién
   generado a `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` del servidor
   (el secreto solo se muestra una vez).
3. Comprobar que `ALLOW_PUBLIC_SIGNUP` **no** vale `false` en el entorno
   del frontend (o que el email está en `SIGNUP_ALLOWLIST`): con el alta
   cerrada no se crean cuentas nuevas tampoco por OAuth, aunque los
   botones se vean en `/sign-in` para las cuentas ya existentes.
4. Reiniciar/redesplegar el frontend y comprobar que aparecen solo los
   botones con credenciales completas **y utilizables** (una clave .p8 de
   Apple corrupta oculta su botón en vez de dejarlo muerto), que una
   cuenta nueva con email verificado entra aprobada sin aprobación manual
   y que el email de una cuenta existente entra en esa misma cuenta
   (antes, una sola vez, el script `mark-approved-email-verified.mjs` con
   `--dry-run` y luego sin él, como se explica arriba).

## Comportamiento

- **Cuenta nueva**: se crea automáticamente y **aprobada**, sin aprobación
  manual, si el proveedor afirma que el email está verificado. El texto
  bajo los botones («Al continuar aceptas los Términos…») es la aceptación
  legal que se sella en la cuenta.
- **Cuenta existente con el mismo email**: se vincula a esa cuenta, no se
  crea una segunda. La vinculación implícita exige email verificado en el
  proveedor **y** `emailVerified` en la cuenta local (sin proveedores de
  confianza): así nadie pre-registra el email de otra persona para capturar
  su identidad OAuth. Las cuentas creadas por email nunca verificaron el
  buzón (no hay envío de verificación), así que antes de encender los
  proveedores hay que marcar las ya aprobadas:
  `MONGODB_URI=... node scripts/mark-approved-email-verified.mjs --dry-run`
  y después sin `--dry-run`. Solo toca cuentas `approved` o anteriores a la
  aprobación (sin `accountStatus`); las `pending`/`rejected` no se tocan.
  Si aun así la vinculación se rechaza, el usuario vuelve a `/sign-in` con
  un aviso y puede entrar con email y contraseña.
- **Cuenta pendiente o rechazada**: nunca obtiene sesión, tampoco por
  OAuth (gate en `databaseHooks.session.create` y en `require-user`).
- **Alta cerrada**: con `ALLOW_PUBLIC_SIGNUP=false` en producción no se
  crean cuentas nuevas tampoco por OAuth (solo entran las ya existentes y
  los emails de `SIGNUP_ALLOWLIST`). Para que Google/Apple creen cuentas,
  esa variable no debe valer `false`.
- **Anti-abuso**: email verificado obligatorio por proveedor y rate limit
  por IP en `/sign-in/social` (10/min) y en cada callback (20/min), además
  del límite general de `/api/auth`.

## URLs de callback (registrar tal cual en cada proveedor)

| Proveedor | Callback / Return URL |
|---|---|
| Google | `https://gerarai.es/api/auth/callback/google` |
| Apple | `https://gerarai.es/api/auth/callback/apple` |
| GitHub | `https://gerarai.es/api/auth/callback/github` |

El host debe coincidir con `BETTER_AUTH_URL`. Si algún día cambia el
dominio canónico, hay que actualizar el callback en los tres proveedores.

## Variables de entorno (frontend)

```dotenv
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
APPLE_CLIENT_ID=          # Services ID, no el App ID
APPLE_TEAM_ID=
APPLE_KEY_ID=
APPLE_PRIVATE_KEY=        # contenido del .p8; saltos de línea como \n
APPLE_CLIENT_SECRET=      # alternativa: JWT pregenerado (caduca ≤6 meses)
GITHUB_CLIENT_ID=
GITHUB_CLIENT_SECRET=
```

## Crear las credenciales

Los secretos van solo al `.env` del servidor (permisos 600), nunca al repo
ni a un chat.

### Google (Google Cloud Console)

1. Crea o elige un proyecto en <https://console.cloud.google.com>.
2. **Google Auth Platform → Branding**: nombre «GerarAI», email de soporte,
   dominio autorizado `gerarai.es`, enlaces a `https://gerarai.es/privacidad`
   y `https://gerarai.es/terminos`. Publica la app (estado «In production»);
   en modo Testing solo entran los test users que añadas.
3. **Google Auth Platform → Clients → Create client**: tipo
   **Web application**, nombre «GerarAI web».
   - Authorized JavaScript origins: `https://gerarai.es`
   - Authorized redirect URIs: `https://gerarai.es/api/auth/callback/google`
4. Copia el **Client ID** a `GOOGLE_CLIENT_ID` y el **Client secret** a
   `GOOGLE_CLIENT_SECRET`.

### Apple (Apple Developer, requiere membresía de pago)

1. <https://developer.apple.com/account> → **Certificates, Identifiers &
   Profiles → Identifiers**. Crea un **App ID** (p. ej. `es.gerarai.app`)
   con la capacidad **Sign in with Apple** activada.
2. Crea un **Services ID** (p. ej. `es.gerarai.signin`): ese identificador
   es `APPLE_CLIENT_ID`. Activa **Sign in with Apple**, pulsa **Configure**,
   elige el App ID anterior como Primary App ID, en **Domains and
   Subdomains** pon `gerarai.es` y en **Return URLs**
   `https://gerarai.es/api/auth/callback/apple`.
3. **Keys → Create a key** con **Sign in with Apple** (asociada al App ID),
   descarga el archivo `.p8` (solo se puede descargar una vez) y anota el
   **Key ID**. El **Team ID** está en la esquina superior derecha del portal
   (Membership details).
4. En el servidor: `APPLE_TEAM_ID`, `APPLE_KEY_ID` y `APPLE_PRIVATE_KEY`
   con el contenido del `.p8` (saltos como `\n` en una sola línea). El
   servidor firma el client secret JWT y lo renueva solo; no hace falta
   `APPLE_CLIENT_SECRET`.
5. Apple no acepta `localhost` como return URL: probar en producción o con
   un túnel HTTPS. Quien oculte su email entrará con una dirección
   `@privaterelay.appleid.com`; para poder escribirle, registra el dominio
   de envío en **Services → Sign in with Apple for Email Communication**.

### GitHub (OAuth App)

1. GitHub → **Settings → Developer settings → OAuth Apps → New OAuth App**
   (o en los ajustes de la organización).
2. Application name «GerarAI», Homepage URL `https://gerarai.es`,
   Authorization callback URL
   `https://gerarai.es/api/auth/callback/github`.
3. Copia el **Client ID** a `GITHUB_CLIENT_ID`, genera un **client secret**
   y ponlo en `GITHUB_CLIENT_SECRET`.

## Encenderlo en producción

1. (Una vez) `scripts/mark-approved-email-verified.mjs` con `--dry-run` y
   luego sin él, para que las cuentas aprobadas existentes se vinculen sin
   duplicarse.
2. Pon las variables en el `.env` del frontend y redespliega/reinicia el
   frontend. Los botones aparecen solos en `/sign-in` y `/sign-up`.
3. Comprueba con una cuenta nueva de Google: debe entrar directa a
   `/inicio` sin pasar por aprobación, y con el email de una cuenta
   existente debe entrar en esa misma cuenta.
