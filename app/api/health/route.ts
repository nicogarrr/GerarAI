import { NextResponse } from 'next/server';
import { APP_BUILD_SHA_SHORT, APP_VERSION } from '@/lib/config/brand';

/**
 * Sonda de vida del frontend en Vercel (liveness): 200 con un JSON mínimo
 * mientras el proceso sirva peticiones. Sin sesión, sin base de datos, sin
 * secretos ni llamadas a terceros: cualquier dependencia haría que una caída
 * ajena tumbase también la sonda. Pública a propósito (el middleware ya deja
 * fuera /api/*): la usan el balanceador y la monitorización.
 *
 * Incluye `version` y `build` de la única fuente (lib/config/brand, la
 * misma que pinta el pie y Ajustes): repetir esta sonda tras un despliegue
 * y ver dos `build` distintos alternando delata dos contenedores del
 * frontend sirviendo a la vez (alias compartido tras un swap), que es la
 * causa de ver SHAs distintos en pie/forgot/Ajustes. Sin SHA horneado
 * (build local) el campo no sale: no se inventa una versión.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export function GET() {
    return NextResponse.json(
        {
            estado: 'ok',
            marca: new Date().toISOString(),
            ...(APP_VERSION ? { version: APP_VERSION } : {}),
            ...(APP_BUILD_SHA_SHORT ? { build: APP_BUILD_SHA_SHORT } : {}),
        },
        { headers: { 'Cache-Control': 'no-store' } },
    );
}
