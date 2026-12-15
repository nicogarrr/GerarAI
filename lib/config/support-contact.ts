/**
 * Dirección pública de soporte: opt-in explícito por despliegue
 * (NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY). Sin env no se publica ninguna
 * dirección y Ayuda/Privacidad/Términos enlazan /help#contacto. Cualquier
 * dirección aprobada por el titular es válida aquí, incluida la suya
 * (decisión de Nico, 15-dic-2026: ya no hay lista de exclusión).
 *
 * Este módulo solo lo importan server components y route handlers; los
 * componentes de cliente (HelpTabs) reciben el valor ya resuelto por prop,
 * así la resolución no viaja en el bundle del cliente.
 */
export const SUPPORT_EMAIL_DISPLAY = process.env.NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY?.trim() || '';
