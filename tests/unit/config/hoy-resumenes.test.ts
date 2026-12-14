import { describe, expect, it } from 'vitest';

import { isHoyPulsoEnabled, isResumenesSesionEnabled } from '@/lib/config/hoy-resumenes';

describe('flags de Hoy y resúmenes de sesión', () => {
    it('apagados por defecto: las pantallas no existen para el usuario', () => {
        expect(isHoyPulsoEnabled({})).toBe(false);
        expect(isHoyPulsoEnabled({ PULSO_HOY_ENABLED: '0' })).toBe(false);
        expect(isHoyPulsoEnabled({ PULSO_HOY_ENABLED: 'true' })).toBe(false);
        expect(isResumenesSesionEnabled({})).toBe(false);
        expect(isResumenesSesionEnabled({ RESUMENES_SESION_ENABLED: '0' })).toBe(false);
        expect(isResumenesSesionEnabled({ RESUMENES_SESION_ENABLED: 'true' })).toBe(false);
    });

    it('cada pantalla se enciende solo con su flag exacto', () => {
        expect(isHoyPulsoEnabled({ PULSO_HOY_ENABLED: '1' })).toBe(true);
        expect(isHoyPulsoEnabled({ RESUMENES_SESION_ENABLED: '1' })).toBe(false);
        expect(isResumenesSesionEnabled({ RESUMENES_SESION_ENABLED: ' 1 ' })).toBe(true);
        expect(isResumenesSesionEnabled({ PULSO_HOY_ENABLED: '1' })).toBe(false);
    });
});
