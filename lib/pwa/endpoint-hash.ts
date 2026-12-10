/**
 * SHA-256 hex del endpoint de una suscripción push. Es el MISMO resumen que
 * `endpoint_hash()` del backend (data-engine/app/services/web_push.py): el
 * servidor nunca expone endpoints en crudo, así que el cliente resume el
 * suyo y compara contra la lista de `endpoint_hashes` del estado.
 */
export async function endpointHashHex(endpoint: string): Promise<string> {
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(endpoint));
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, '0')).join('');
}
