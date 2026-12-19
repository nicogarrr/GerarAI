import { describe, expect, it } from 'vitest';
import { factDisplayAudit } from '@/lib/research/fact-display-audit';

describe('BPA básico en Finanzas', () => {
    const fact = { metric: 'eps_basic', period: '2025-12-31', unit: 'EUR/share', value: '1.55' };
    it('no muestra un total de divisa como BPA básico', () => expect(factDisplayAudit('TEST', { ...fact, unit: 'EUR' })).not.toBeNull());
    it('no muestra un total enorme mal rotulado', () => expect(factDisplayAudit('TEST', { ...fact, value: '1250000' }, 'en')).not.toBeNull());
    it('conserva BPA básico real incluso si es cero', () => {
        expect(factDisplayAudit('TEST', fact)).toBeNull();
        expect(factDisplayAudit('TEST', { ...fact, value: '0' })).toBeNull();
    });
});
