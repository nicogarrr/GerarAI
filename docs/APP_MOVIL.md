# App móvil de GerarAI: decisión y secuencia

**Fecha:** 2026-12-12. **Decisión:** PWA instalable ahora; tiendas (Capacitor)
solo tras cerrar la v1.5 vendible y con cuentas de desarrollador del dueño.
Nada de publicar en tiendas, crear cuentas ni gastar sin decisión expresa.

## Estado real (verificado en código, main 753d707d)

La PWA ya existe y es seria: manifest standalone con iconos 192/512 `any` y
`maskable`, capturas reales, `apple-touch-icon` 180, metadatos Apple
(`appleWebApp`), viewport con `viewportFit: cover` y safe-area, navegación
móvil (BottomNav/MobileNav), service worker honesto (solo estáticos
inmutables; nada autenticado en caché; fallback «sin conexión» sin fingir
lectura offline), Web Push con VAPID (backend `web_push.py`, opt-in por tipo
de evento), banner de instalación y tarjeta de instalación con instrucciones
iOS. Auth: better-auth con TOTP; borrado de cuenta en la app ya existe
(requisito de ambas tiendas). Faltaban accesos directos del icono y splash
de iOS: PR #8213.

## Comparativa sobre este frontend (Next.js SSR + server actions)

| Vía | Reutilización | Push | Biometría | Offline | Riesgo |
|---|---|---|---|---|---|
| PWA instalable | 100 % | Android sí; iOS ≥16.4 solo instalada en pantalla de inicio | Passkeys WebAuthn posibles; sin Face ID de app | Honesto: sin lectura offline autenticada | Sin tiendas: descubrimiento = web; instalación iOS manual |
| Capacitor | ~95 % del UI, pero el SSR no se empaqueta: o URL remota (riesgo de rechazo 4.2 «web reempaquetada») o shell estático + API con token | APNs/FCM nativos, fiables | Plugin nativo | Caché propia posible | Revisión Apple/Google, cuentas, firma, Mac/Xcode para iOS |
| React Native/Expo | Solo lógica/API; UI reescrita | Nativo | Nativo | Nativo | Segunda app que mantener para siempre |
| Nativa Swift/Kotlin | Nada | Nativo | Nativo | Nativo | Dos apps; inviable para un solo desarrollador |

## Tiendas: coste y requisitos (fuentes consultadas 2026-12-12)

- **Apple Developer Program: 99 USD/año** (precio local al inscribirse);
  individuo = tu nombre legal como vendedor; organización = entidad legal
  con D-U-N-S. Fuente: https://developer.apple.com/programs/enroll/
- **Google Play Console: 25 USD una sola vez.** Las apps de servicios
  financieros exigen **cuenta de organización** (D-U-N-S, puede tardar hasta
  30 días); las cuentas personales nuevas además pasan test cerrado de
  12 testers × 14 días. Fuentes: ayuda de Play Console (registro y tipos de
  cuenta) y política de servicios financieros:
  https://support.google.com/googleplay/android-developer/answer/9876821
- **Apple, revisión financiera:** 4.2 (más que una web reempaquetada), 2.1
  (cuenta demo con datos para el revisor), 5.1.1 (privacidad pública y
  borrado de cuenta en la app — ya existe), 3.1.1 (suscripción digital
  dentro de la app = IAP; en la UE, comisión 15 % en Small Business Program
  con IAP, 10 % con pago alternativo/enlace externo, desde 2026-10-01:
  https://www.apple.com/gw/newsroom/2026/08/apple-announces-changes-for-apps-in-the-european-union/).
  Servicios regulados se envían desde la entidad que presta el servicio.
- **Google Play:** declaración de funciones financieras, formulario de
  seguridad de datos, política de privacidad pública, cumplir la normativa
  local (en España: no presentarse como asesoramiento personalizado sin
  autorización; disclaimers de investigación, no recomendación).
- **Push nativo:** APNs exige cuenta Apple de pago; FCM es gratuito.
  Capacitor: https://capacitorjs.com/docs/v8/apis/push-notifications

## Secuencia recomendada

1. **Ahora (sin gasto):** PWA completa (PR #8213) + verificar móvil con
   sesión real; medir instalación/push antes de construir tiendas.
2. **Con la v1.5 vendible y dictamen legal:** decidir identidad fiscal
   (autónomo vs SL) y crear cuentas de organización en ambas tiendas
   (D-U-N-S primero: es el cuello de botella de calendario).
3. **Capacitor como shell con valor nativo real** (push APNs/FCM, biometría
   para desbloquear, deep links, badge), consumiendo la API existente con
   token; cuenta demo poblada para revisores; ficha en español con
   disclaimers. Android puede adelantarse con TWA si solo se busca
   presencia en Play, pero la cuenta de organización sigue siendo obligatoria.
4. **No** React Native ni nativa salvo que la app móvil supere a la web en
   uso medido.

Coste fijo de tiendas año 1: 99 USD + 25 USD ≈ 124 USD, y 99 USD/año después,
más la comisión sobre suscripciones vendidas dentro de la app (evitable en
parte vendiendo en web, con las reglas UE citadas). El coste real es tiempo:
shell Capacitor + revisión + mantenimiento de dos fichas, estimado en
2–4 semanas de trabajo repartidas, no en dinero.

## Preparado en el repo (2026-12-12, sin cuentas ni gasto)

- `capacitor.config.json`: `appId` provisional `app.gerarai.mobile`
  (cambiable gratis hasta la primera publicación; decidirlo con el dominio
  definitivo), `webDir: mobile/www`, sin `server.url` remoto a propósito.
- `mobile/www/index.html`: shell local honesto («aún no está publicada»)
  para que `cap sync` tenga un `webDir` real; no es la app ni finge serlo.
- Guard `tests/unit/pwa/capacitor-prepared.test.ts`: formato de `appId`,
  prohibición de URL remota y de credenciales en la config.
- Sin dependencias nuevas: `@capacitor/*` se instala el día que se cree el
  shell nativo, no antes (peso y superficie sin uso).

## Lista exacta para Nicolás el día de las tiendas

1. Identidad fiscal: autónomo o SL (dictamen legal MiFID antes de cobrar).
2. D-U-N-S de la entidad (cuello de botella: hasta 30 días en Google).
3. Apple Developer Program: 99 USD/año, cuenta de organización.
4. Google Play Console: 25 USD una vez, cuenta de organización
   (obligatoria en servicios financieros).
5. Mac con Xcode (o CI macOS) para compilar/firmar iOS; Android Studio
   para Android. Certificados y keystore fuera del repo.
6. APNs key (Apple) y proyecto FCM (Google) para push nativo.
7. Cuenta demo poblada para revisores (Apple 2.1) y declaración de
   funciones financieras + seguridad de datos (Google Play).
8. Decidir `appId` definitivo y dominio (sustituir duckdns) antes de la
   primera ficha: el `appId` no se puede cambiar tras publicar.
9. Política de privacidad pública y borrado de cuenta en la app
   (ya existe) enlazados en ambas fichas; capturas reales es/en.
10. Precio/IAP: vender en web o IAP en la app (comisión UE citada arriba).
