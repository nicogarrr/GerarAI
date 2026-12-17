import { NextResponse } from 'next/server';
import { getBackendStatusProbe } from '@/lib/system/backend-status-probe';

/**
 * Sonda del backend FastAPI para la banda global de mantenimiento
 * (components/system/ServiceStatusBanner.tsx) y monitores externos: GET
 * /api/health del motor con un timeout corto. No es la sonda de vida del
 * frontend (app/api/health): esa solo dice que Next responde, y el fallo
 * que hay que detectar es el del motor. Sin sesión y sin datos: solo
 * revela si el backend responde o no.
 *
 * La sonda vive en lib/system/backend-status-probe (contrato completo
 * allí) para que la página pública /estado la espere en el servidor y
 * pinte el estado real en el HTML inicial, compartiendo la misma caché
 * de 15 s: esta ruta no cambia de contrato ni de códigos HTTP.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export async function GET() {
  const result = await getBackendStatusProbe();
  return NextResponse.json(result.body, {
    status: result.status,
    headers: { 'Cache-Control': 'no-store' },
  });
}
