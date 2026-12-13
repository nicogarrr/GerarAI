import type { DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';

// Solo en pruebas de mutación: resolver los canales sin red y con una
// suscripción válida. La aplicación conserva su propia lógica de bloqueo.
export async function fetchDeliveryChannels(): Promise<DeliveryChannelsData> {
    return {
        telegramSubs: [{ chat_id: 'test', enabled: true, event_type: 'price_alert' }],
        emailStatus: { email: 'test@example.invalid', smtp: false, preferences: [] },
        pushStatus: { enabled: true, public_key: 'test', devices: 0, preferences: [] },
    };
}
