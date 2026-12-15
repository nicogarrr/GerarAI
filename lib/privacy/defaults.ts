/**
 * Privado por defecto: perfil, cartera y comunidad nacen cerrados y
 * solo se abren con una acción explícita del usuario.
 *
 * Estado real (15-dic-2026): el perfil inversor y la cartera pública
 * son opt-in con interruptores que nacen apagados y sin fila no hay
 * perfil (community_profiles); publicar en Comunidad exige elegir
 * username y las listas compartidas nacen con visibilidad `link`
 * (solo quien tiene el enlace), no `community`. Este módulo fija esa
 * política en un solo sitio para que la UI la declare y los tests la
 * protejan: ningún valor por defecto puede pasar a público sin
 * cambiar aquí y romper el guard.
 */
export const PRIVACY_DEFAULTS = {
    /** El perfil (username incluido) no se muestra a nadie hasta publicar. */
    profile: 'private',
    /** La cartera nunca se comparte por defecto; abrirla es opt-in y solo con pesos. */
    portfolio: 'private',
    /** Comunidad: sin username elegido no se publica nada. */
    community: 'opt-in',
    /** Listas compartidas: enlace revocable, fuera de la biblioteca común. */
    sharedListVisibility: 'link',
} as const;

export type PrivacySurface = keyof typeof PRIVACY_DEFAULTS;

/** ¿Este valor por defecto expone algo sin acción explícita? */
export function isPrivateByDefault(surface: PrivacySurface): boolean {
    const value = PRIVACY_DEFAULTS[surface];
    return value === 'private' || value === 'opt-in' || value === 'link';
}
