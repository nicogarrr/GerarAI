// Correo de contacto del producto: el mismo que ya usan las notificaciones de
// "Pedir acceso" y el User-Agent de SEC. Se puede sobreescribir por despliegue
// con NEXT_PUBLIC_SUPPORT_EMAIL.
const LEGACY_SUPPORT_FALLBACK = 'nicoiglesiasgarcia10@gmail.com';
const configuredSupportEmail = process.env.NEXT_PUBLIC_SUPPORT_EMAIL?.trim() || '';
export const SUPPORT_EMAIL = configuredSupportEmail || LEGACY_SUPPORT_FALLBACK;

// This is an explicit opt-in to publish a support address in Help and the
// public footer. The address used for existing support workflows is separate.
const approvedPublicSupportEmail = process.env.NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY?.trim() || '';
export const SUPPORT_EMAIL_DISPLAY = approvedPublicSupportEmail.toLowerCase() === LEGACY_SUPPORT_FALLBACK
    ? ''
    : approvedPublicSupportEmail;

// Version del paquete incrustada por Next en el build. Si falta, no se muestra.
export const APP_VERSION = process.env.NEXT_PUBLIC_APP_VERSION?.trim() || '';

// SHA del commit desplegado, incrustado en el build por next.config.ts
// (NEXT_PUBLIC_BUILD_SHA <- APP_BUILD_SHA del Dockerfile, que dep-rapido-a.sh
// exporta con el SHA fijado del deploy). Es lo que permite verificar desde
// fuera qué build sirve producción; la versión sola (0.7.0) no lo permite.
// Sin SHA (build local sin APP_BUILD_SHA), no se muestra nada.
const buildSha = (process.env.NEXT_PUBLIC_BUILD_SHA ?? '').trim();
export const APP_BUILD_SHA = /^[0-9a-f]{40}$/i.test(buildSha) ? buildSha.toLowerCase() : '';
// Corto de 8, igual que SHORT=${SHA:0:8} en deploy-rapido.sh y que la
// etiqueta de imagen main-<short>: «v0.7.0 · 2138ea0a» verifica el build.
export const APP_BUILD_SHA_SHORT = APP_BUILD_SHA.slice(0, 8);
