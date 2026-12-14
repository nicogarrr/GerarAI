import { describe, expect, it } from 'vitest';

import { isHoyPulsoEnabled, isResumenesSesionEnabled } from '@/lib/config/hoy-resumenes';

describe('flags de Hoy y resúmenes de sesión', () => {
    it('encendidas por defecto: las pantallas existen para el usuario', () => {
        expect(isHoyPulsoEnabled({})).toBe(true);
        expect(isHoyPulsoEnabled({ PULSO_HOY_ENABLED: 'true' })).toBe(true);
        expect(isResumenesSesionEnabled({})).toBe(true);
        expect(isResumenesSesionEnabled({ RESUMENES_SESION_ENABLED: ' 1 ' })).toBe(true);
    });

    it('cada pantalla se apaga solo con su interruptor de emergencia', () => {
        expect(isHoyPulsoEnabled({ PULSO_HOY_ENABLED: '0' })).toBe(false);
        expect(isHoyPulsoEnabled({ PULSO_HOY_ENABLED: ' false ' })).toBe(false);
        expect(isHoyPulsoEnabled({ RESUMENES_SESION_ENABLED: '0' })).toBe(true);
        expect(isResumenesSesionEnabled({ RESUMENES_SESION_ENABLED: 'off' })).toBe(false);
        expect(isResumenesSesionEnabled({ PULSO_HOY_ENABLED: '0' })).toBe(true);
    });
});
