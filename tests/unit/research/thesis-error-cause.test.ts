import { describe, expect, it } from 'vitest';

import { thesisFailureCauseKey } from '@/lib/research/thesis-error-cause';
import es from '@/lib/i18n/messages/es/research.json';
import en from '@/lib/i18n/messages/en/research.json';

// Auditoría 6, hallazgo 9 (y auditoría 7, hallazgo 11): «La generación
// falló (InternalError)» no explica la causa. La clase cruda del backend
// se traduce a lenguaje claro (cuota, proveedor, caída…); si no se
// reconoce, se listan las causas posibles en vez de un genérico.
describe('thesisFailureCauseKey', () => {
    it.each([
        ['ThesisInferenceQuotaError', 'research.thesisGenerate.failedCause.quota'],
        ['JevCreditExhausted', 'research.thesisGenerate.failedCause.quota'],
        ['FreeLLMUnavailable', 'research.thesisGenerate.failedCause.unavailable'],
        ['ProviderHTTPError', 'research.thesisGenerate.failedCause.provider'],
        ['InternalError', 'research.thesisGenerate.failedCause.server'],
        ['ConnectTimeout', 'research.thesisGenerate.failedCause.timeout'],
        ['ChatDeadlineExpired', 'research.thesisGenerate.failedCause.timeout'],
        ['DispatchFailedCapReached', 'research.thesisGenerate.failedCause.queue'],
        ['StaleRun', 'research.thesisGenerate.failedCause.stale'],
        ['TenantAccessError', 'research.thesisGenerate.failedCause.access'],
    ])('traduce %s a %s', (errorClass, key) => {
        expect(thesisFailureCauseKey(errorClass)).toBe(key);
    });

    it('no inventa una causa ausente o desconocida', () => {
        expect(thesisFailureCauseKey(null)).toBe('research.thesisGenerate.failedCause.unknown');
        expect(thesisFailureCauseKey(undefined)).toBe('research.thesisGenerate.failedCause.unknown');
        expect(thesisFailureCauseKey('AlgoRaroDelFuturo')).toBe('research.thesisGenerate.failedCause.unknown');
        expect(thesisFailureCauseKey('constructor')).toBe('research.thesisGenerate.failedCause.unknown');
    });

    it('todas las claves devueltas existen en ES y en EN', () => {
        const keys = [
            'quota', 'unavailable', 'provider', 'server', 'timeout', 'queue', 'stale', 'access', 'unknown',
        ];
        for (const cause of keys) {
            expect(typeof (es as unknown as Record<string, Record<string, Record<string, Record<string, string>>>>).thesisGenerate.failedCause[cause]).toBe('string');
            expect(typeof (en as unknown as Record<string, Record<string, Record<string, Record<string, string>>>>).thesisGenerate.failedCause[cause]).toBe('string');
        }
    });
});
