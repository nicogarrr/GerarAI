import { describe, expect, it, vi } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';

// Los diccionarios mezclan `{var}` y `{{var}}` y la
// interpolación solo sustituía la llave simple, así que /knowledge pintaba
// «Ingesta: {9 dic 2026} · {998} fragmentos · RAG: {0}/{998}…».
describe('interpolate acepta {var} y {{var}} como el mismo hueco', () => {
    it('la doble llave se sustituye igual que la simple', () => {
        const t = createTranslator('es');
        expect(t('knowledge.freshnessIngested', { date: '9 dic 2026' })).toBe('Añadido el 9 dic 2026');
        expect(t('research.fichaDoctrineTitle', { ticker: 'AAPL' })).toBe('Qué dice la doctrina sobre AAPL');
    });

    it('la llave simple sigue funcionando', () => {
        const t = createTranslator('es');
        expect(t('auth.accessRequest.errors.noteTooLong', { max: 280 })).toContain('280');
        expect(t('brain.aiAvailability.wait', { seconds: 45 })).toContain('45 s');
    });

    it('conteos enteros con separador de miles es-ES; el año no se agrupa', () => {
        const t = createTranslator('es');
        // «1151 comprobaciones» y «1818 fragmentos» salían sin separador:
        // la interpolación pintaba el entero en crudo.
        expect(t('help.status.historyNoSplit', { checks: 1151, since: '1 dic' })).toContain('1.151 comprobaciones');
        expect(t('knowledge.freshnessRagIndexed', { indexed: 1818, total: 1818 })).toContain('1.818 de 1.818 fragmentos');
        expect(t('help.status.historyNoSplit', { checks: 55, since: '1 dic' })).toContain('55 comprobaciones');
    });

    it('sin variable no inventa nada: en desarrollo lanza; en producción declara ausencia, nunca el hueco literal', () => {
        const t = createTranslator('es');
        expect(() => t('knowledge.freshnessIngested', {})).toThrow(/Falta la variable/);
        vi.stubEnv('NODE_ENV', 'production');
        try {
            // «v{version}» crudo en un aria-label (auditoría 15-dic) no vuelve.
            expect(t('research.fichaThesisVersionShort', {})).toBe('tesis v—');
            expect(t('knowledge.freshnessIngested', {})).not.toContain('{');
        } finally {
            vi.unstubAllEnvs();
        }
    });
});
