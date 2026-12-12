/**
 * Contenido de `/.well-known/security.txt` (RFC 9116).
 *
 * El canal de reporte de vulnerabilidades es el advisory privado de GitHub
 * (el mismo de SECURITY.md). El correo de soporte solo se publica si el
 * despliegue lo aprobó para publicación (`NEXT_PUBLIC_SUPPORT_EMAIL_DISPLAY`,
 * ver lib/config/brand.ts): el correo interno de soporte nunca se expone
 * aquí por defecto.
 *
 * Módulo puro: la ruta lo sirve y el guard lo prueba sin levantar Next.
 */

export const SECURITY_ADVISORY_URL =
    'https://github.com/nicogarrr/GerarAI/security/advisories/new';

const YEAR_MS = 365 * 24 * 60 * 60 * 1000;

export function buildSecurityTxt(args: {
    now?: Date;
    /** Correo aprobado para publicación; vacío = no se publica ninguno. */
    publicSupportEmail?: string;
    /** Origen público del despliegue (https://…), si está configurado. */
    siteUrl?: string;
}): string {
    const now = args.now ?? new Date();
    const lines = [
        '# GerarAI - reporte responsable de vulnerabilidades',
        '# No abras un issue publico: usa el canal privado de GitHub.',
        `Contact: ${SECURITY_ADVISORY_URL}`,
    ];
    const email = (args.publicSupportEmail ?? '').trim();
    // Solo un correo con forma plausible; nunca un valor de plantilla.
    if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        lines.push(`Contact: mailto:${email}`);
    }
    lines.push(`Expires: ${new Date(now.getTime() + YEAR_MS).toISOString()}`);
    lines.push('Preferred-Languages: es, en');
    const site = (args.siteUrl ?? '').trim().replace(/\/+$/, '');
    if (/^https:\/\/[^\s/]+$/.test(site)) {
        lines.push(`Canonical: ${site}/.well-known/security.txt`);
    }
    lines.push('Policy: https://github.com/nicogarrr/GerarAI/blob/main/SECURITY.md');
    return `${lines.join('\n')}\n`;
}
