import { SUPPORT_EMAIL_DISPLAY } from '@/lib/config/support-contact';
import { buildSecurityTxt } from '@/lib/security/security-txt';

/**
 * RFC 9116: canal de reporte responsable descubrible por herramientas.
 * Sin sesión y sin datos: solo el advisory privado de GitHub y, si el
 * despliegue lo aprobó para publicación, el correo público de soporte.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export function GET() {
    return new Response(
        buildSecurityTxt({
            publicSupportEmail: SUPPORT_EMAIL_DISPLAY,
            siteUrl: process.env.NEXT_PUBLIC_SITE_URL,
        }),
        {
            headers: {
                'Content-Type': 'text/plain; charset=utf-8',
                'Cache-Control': 'public, max-age=86400',
            },
        },
    );
}
