'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';

export type DeliveryTestChannel = 'telegram' | 'email' | 'push';

export type DeliveryTestResult = {
    channel: string;
    /** delivered | not_configured | skipped | cooldown | failed | unknown */
    status: string;
    error: string | null;
    retry_after_seconds?: number | null;
};

/**
 * POST /api/alerts/delivery-test: un mensaje de prueba rotulado al destino
 * propio verificado del usuario (su chat, su correo, sus dispositivos),
 * máximo uno por hora y canal. Sin destino o sin configuración del servidor
 * el backend responde not_configured/skipped y no envía nada: aquí no se
 * crean credenciales ni se promete una entrega que no ocurrió.
 */
export async function sendDeliveryTest(channel: DeliveryTestChannel): Promise<DeliveryTestResult> {
    await requireAuthenticatedUser();
    // Una server action recibe argumentos arbitrarios del cliente.
    if (!(['telegram', 'email', 'push'] as readonly string[]).includes(channel)) {
        throw new Error('Canal no válido');
    }
    return researchRequest<DeliveryTestResult>('/api/alerts/delivery-test', {
        method: 'POST',
        body: jsonBody({ channel }),
    });
}
