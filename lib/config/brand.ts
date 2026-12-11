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
