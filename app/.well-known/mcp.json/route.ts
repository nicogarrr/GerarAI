import { buildMcpDiscovery } from '@/lib/security/mcp-discovery';

/**
 * Discovery público del MCP de solo lectura (/.well-known/mcp.json).
 * Sin sesión y sin datos: solo dónde está el endpoint y cómo se
 * autentica. Las herramientas concretas dependen de los scopes de
 * cada clave y solo se anuncian tras autenticarse en POST /api/mcp.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export function GET() {
    return Response.json(buildMcpDiscovery(), {
        headers: { 'Cache-Control': 'public, max-age=86400' },
    });
}
