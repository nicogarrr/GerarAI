import { describe, expect, it } from 'vitest';
import { dcaActiveValuesText } from '@/lib/settings/dca-active-values';
import { ibkrSyncStatus, IBKR_STALE_AFTER_DAYS } from '@/lib/settings/ibkr-sync-status';
import { llmQuotaAlert } from '@/lib/settings/llm-quota-status';
import { createTranslator } from '@/lib/i18n/translate';

const es = createTranslator('es');
const en = createTranslator('en');

const daysAgo = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();

describe('ibkrSyncStatus', () => {
    it('sin conexión o sin datos: no conectado', () => {
        expect(ibkrSyncStatus(null)).toEqual({ kind: 'not-connected' });
        expect(ibkrSyncStatus({ connected: false, last_success_at: daysAgo(1) })).toEqual({ kind: 'not-connected' });
    });

    it('conectado sin ninguna sincronización (o fecha inválida): nunca', () => {
        expect(ibkrSyncStatus({ connected: true, last_success_at: null })).toEqual({ kind: 'never' });
        expect(ibkrSyncStatus({ connected: true, last_success_at: 'no-fecha' })).toEqual({ kind: 'never' });
    });

    it('sincronizado hace 11 días: obsoleto, como en la auditoría (IBKR 30 nov)', () => {
        expect(ibkrSyncStatus({ connected: true, last_success_at: daysAgo(11) })).toEqual({ kind: 'stale', days: 11 });
    });

    it('sincronizado ayer: al día; el umbral es 3 días', () => {
        expect(IBKR_STALE_AFTER_DAYS).toBe(3);
        expect(ibkrSyncStatus({ connected: true, last_success_at: daysAgo(1) })).toEqual({ kind: 'ok', days: 1 });
        expect(ibkrSyncStatus({ connected: true, last_success_at: daysAgo(3) }).kind).toBe('stale');
    });
});

describe('llmQuotaAlert', () => {
    const leg = (over: Record<string, unknown>) => ({
        id: 'opencode-go', label: 'OpenCode Go', provider: 'opencode-go-subscription', model: 'deepseek-v4.1-flash',
        active: true, state: 'ok' as const, estimated: false, limited_until: null, quota: null, today: null, published_limits: null,
        ...over,
    });
    const usage = (legs: ReturnType<typeof leg>[], source = 'platform') => ({ source: source as 'platform', generated_at: '2026-12-10T00:00:00Z', legs, message: null });

    it('sin uso o con clave propia: sin aviso', () => {
        expect(llmQuotaAlert(null)).toBeNull();
        expect(llmQuotaAlert(usage([leg({})], 'tenant'))).toBeNull();
    });

    it('pata activa con cuota agotada: agotada, con su fecha de renovación', () => {
        expect(llmQuotaAlert(usage([leg({ state: 'limited', limited_until: '2026-12-14T00:00:00Z' })]))).toEqual(
            { kind: 'exhausted', label: 'OpenCode Go', until: '2026-12-14T00:00:00Z' },
        );
    });

    it('cuota agotada sin fecha: agotada sin inventar fecha', () => {
        expect(llmQuotaAlert(usage([leg({ state: 'limited' })]))).toEqual(
            { kind: 'exhausted', label: 'OpenCode Go', until: null },
        );
    });

    it('cuota semanal al 90 %: casi agotada; una pata inactiva no avisa', () => {
        expect(llmQuotaAlert(usage([leg({ quota: { weekly: { percent: 90 } } })]))).toEqual(
            { kind: 'almost', label: 'OpenCode Go', percent: 90 },
        );
        expect(llmQuotaAlert(usage([leg({ active: false, state: 'limited', limited_until: '2026-12-14T00:00:00Z' })]))).toBeNull();
        expect(llmQuotaAlert(usage([leg({ quota: { weekly: { percent: 10 } } })]))).toBeNull();
    });
});

describe('dcaActiveValuesText', () => {
    const dca = (up: number, down: number) => ({
        up_min_level: up, down_max_level: down, configured: true,
        legacy_override_count: 0, legacy_min_level: 2, alerts_enabled: true, trims_enabled: false,
    });
    it('misma frase en el formulario y en el índice, en ambos idiomas', () => {
        expect(dcaActiveValuesText(dca(3, 1) as never, es)).toBe('Valores activos: subida desde 3X; bajada hasta 1X.');
        expect(dcaActiveValuesText(dca(3, 1) as never, en)).toBe('Active values: rising from 3X; falling down to 1X.');
        expect(dcaActiveValuesText(dca(0, 0) as never, es)).toBe('Valores activos: subida desactivada; bajada desactivada.');
    });
});
