import { describe, expect, it } from 'vitest';
import { etiquetaErrorEntrega, etiquetaEstadoEntrega } from '@/lib/alerts/delivery-labels';
import { createTranslator } from '@/lib/i18n/translate';

describe('stored delivery reasons', () => {
    const en = createTranslator('en');
    it('keeps known legacy reasons, distinct from absent records, in ES and EN', () => {
        expect(etiquetaErrorEntrega('No webhook configured for email')).toBe('Sin webhook configurado para el correo');
        expect(etiquetaErrorEntrega('No webhook configured for push', en)).toBe('No webhook configured for push');
        expect(etiquetaErrorEntrega('dispatch_error', en)).toBe('Could not confirm the outcome of the send attempt');
        expect(etiquetaErrorEntrega('dispatch_error')).toBe('No se pudo confirmar el resultado del envío');
        expect(etiquetaEstadoEntrega('sin registro', en)).toBe('no delivery record');
        expect(etiquetaEstadoEntrega('not_configured', en)).toBe('not configured');
        expect(etiquetaErrorEntrega(undefined, en)).toBeNull();
    });
    it('localizes sending and unknown without calling either delivered', () => {
        expect(etiquetaEstadoEntrega('sending')).toBe('envío en curso');
        expect(etiquetaEstadoEntrega('sending', en)).toBe('sending');
        expect(etiquetaEstadoEntrega('unknown')).toBe('entrega sin confirmar');
        expect(etiquetaEstadoEntrega('unknown', en)).toBe('delivery unconfirmed');
    });
    it('does not expose unrecognized provider output', () => {
        expect(etiquetaErrorEntrega('fixture provider stack with private settings')).toBe('Motivo de entrega no disponible');
        expect(etiquetaErrorEntrega('constructor', en)).toBe('Delivery reason unavailable');
    });
});
