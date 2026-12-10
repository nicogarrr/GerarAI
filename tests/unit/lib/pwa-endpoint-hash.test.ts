// Vector de paridad: el resumen del cliente DEBE coincidir con el
// endpoint_hash() del backend (web_push.py) o la autocuración por hash
// se rompe en silencio (re-registro en bucle o dispositivo nunca curado).
// El vector fijo se calculó con hashlib.sha256 del mismo endpoint.
import { describe, expect, it } from 'vitest';

import { endpointHashHex } from '@/lib/pwa/endpoint-hash';

describe('endpointHashHex', () => {
    it('coincide con el vector SHA-256 del backend para un endpoint fijo', async () => {
        await expect(endpointHashHex('https://fcm.googleapis.com/fcm/send/endpoint-de-prueba-123'))
            .resolves.toBe('28078131136e2770c8f5663b216e599e58db5b98fa9f18491effe7a2daaad6fd');
    });

    it('hex en minúsculas y 64 caracteres para cualquier endpoint', async () => {
        const hex = await endpointHashHex('https://updates.push.services.mozilla.com/wpush/v2/abc');
        expect(hex).toMatch(/^[0-9a-f]{64}$/);
    });
});
