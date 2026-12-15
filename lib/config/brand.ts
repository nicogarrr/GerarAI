// Destino operativo de soporte: SOLO configuración explícita de despliegue
// (NEXT_PUBLIC_SUPPORT_EMAIL). Sin fallback implícito: sin env, ningún flujo
// envía ni muestra una dirección (feedback responde 503, las páginas públicas
// enlazan /help#contacto). Cualquier dirección aprobada, incluida la del
// titular, se activa declarándola en el entorno (decisión de Nico, 15-dic-2026).
export const SUPPORT_EMAIL = process.env.NEXT_PUBLIC_SUPPORT_EMAIL?.trim() || '';

// Version del paquete incrustada por Next en el build. Si falta, no se muestra.
export const APP_VERSION = process.env.NEXT_PUBLIC_APP_VERSION?.trim() || '';

// SHA del commit desplegado, incrustado en el build por next.config.ts
// (NEXT_PUBLIC_BUILD_SHA <- APP_BUILD_SHA del Dockerfile, que dep-rapido-a.sh
// exporta con el SHA fijado del deploy). Es lo que permite verificar desde
// fuera qué build sirve producción; la versión sola (0.7.0) no lo permite.
// Sin SHA (build local sin APP_BUILD_SHA), no se muestra nada.
//
// NOTA (re-auditoría A10, equipo DELTA): el env en runtime del contenedor
// del frontend lleva APP_VERSION=08a9b9d (commit del 2026-11-30), obsoleto.
// NUNCA usar APP_VERSION en runtime para el SHA: este valor viene de
// NEXT_PUBLIC_BUILD_SHA, inlinado en tiempo de build por next.config.ts
// (el bloque `env` de Next se sustituye en el build, no se lee del env
// en runtime), así que el APP_VERSION obsoleto del contenedor no lo toca.
// El mismo mecanismo ya lo usa lib/report-client-error.ts.
const buildSha = (process.env.NEXT_PUBLIC_BUILD_SHA ?? '').trim();
export const APP_BUILD_SHA = /^[0-9a-f]{40}$/i.test(buildSha) ? buildSha.toLowerCase() : '';
// Corto de 8, igual que SHORT=${SHA:0:8} en deploy-rapido.sh y que la
// etiqueta de imagen main-<short>: «v0.7.0 · 2138ea0a» verifica el build.
export const APP_BUILD_SHA_SHORT = APP_BUILD_SHA.slice(0, 8);
