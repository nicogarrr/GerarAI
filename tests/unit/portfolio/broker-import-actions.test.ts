import { beforeEach, describe, expect, it, vi } from 'vitest';

import { commitBrokerImport } from '@/lib/actions/broker-import.actions';
import { BROKER_COMMIT_CHUNK, type BrokerPreviewItem } from '@/lib/portfolio/broker-import';
import type { components } from '@/lib/research/openapi.generated';

const request = vi.hoisted(() => vi.fn());
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'test' }) }));
vi.mock('@/lib/cache/requestCache', () => ({ requestCache: { invalidate: vi.fn() } }));
vi.mock('@/lib/research/client', () => ({ jsonBody: JSON.stringify, researchRequest: request }));

const item: BrokerPreviewItem = {
    row_number: 1, ticker: 'TEST', date: '2026-01-05', action: 'buy',
    quantity: 1, price: 50, fees: 0, currency: 'EUR',
};
const reply = {
    success: true, imported_count: 0, duplicates_skipped: 1, import_batch: 'csv-test', message: '',
} satisfies components['schemas']['PortfolioImportCommitOut'];

describe('commitBrokerImport: respuesta de API frente al resultado entre lotes', () => {
    beforeEach(() => { request.mockReset(); });

    it('mantiene el cero real al reimportar sin inventar un fallo parcial', async () => {
        request.mockResolvedValueOnce(reply);
        await expect(commitBrokerImport([item], 'test.csv')).resolves.toEqual({
            success: true, imported_count: 0, duplicates_skipped: 1, message: '',
        });
    });

    it.each([
        ['importadas ausentes', { success: true, duplicates_skipped: 1 }],
        ['importadas nulas', { ...reply, imported_count: null }],
        ['duplicadas ausentes', { success: true, imported_count: 0 }],
        ['duplicadas nulas', { ...reply, duplicates_skipped: null }],
        ['conteo negativo', { ...reply, duplicates_skipped: -1 }],
        ['conteo fraccionario', { ...reply, imported_count: 0.5 }],
        ['recuento inferior al lote', { ...reply, duplicates_skipped: 0 }],
        ['recuento superior al lote', { ...reply, imported_count: 1, duplicates_skipped: 1 }],
        ['respuesta fallida', { ...reply, success: false }],
    ])('no comunica éxito con %s', async (_, result) => {
        request.mockResolvedValueOnce(result);
        await expect(commitBrokerImport([item], 'test.csv')).rejects.toThrow();
    });

    it('solo agrega los lotes confirmados y calcula el parcial en la acción', async () => {
        const items = Array.from({ length: BROKER_COMMIT_CHUNK + 1 }, (_, i) => ({
            ...item, row_number: i + 1, external_ref: String(i),
        }));
        request.mockResolvedValueOnce({ ...reply, imported_count: BROKER_COMMIT_CHUNK, duplicates_skipped: 0 })
            .mockResolvedValueOnce({ ...reply, imported_count: null });
        await expect(commitBrokerImport(items, 'test.csv')).resolves.toMatchObject({
            success: false, partial: true, failed_legs: 1, imported_count: BROKER_COMMIT_CHUNK, duplicates_skipped: 0,
        });
        expect(request).toHaveBeenCalledTimes(2);
    });
});
