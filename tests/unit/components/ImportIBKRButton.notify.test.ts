import { beforeEach, describe, expect, it, vi } from 'vitest';

const t = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
vi.mock('sonner', () => ({ toast: t }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ importFromIBKR: vi.fn(), importIBKRCsv: vi.fn(), importIBKRXml: vi.fn() }));
import { notifyImportResult } from '@/components/portfolio/ImportIBKRButton';

beforeEach(() => vi.clearAllMocks());

// Los toasts pasan por lazyToast (import() diferido de sonner).
async function flush() {
    await vi.dynamicImportSettled();
    for (let i = 0; i < 5; i += 1) await Promise.resolve();
}

describe('notifyImportResult (Flex y fichero, mismos avisos)', () => {
    it('con 8 filas con avisos dice cuántas hay y cuántas quedan sin mostrar', async () => {
        const errors = Array.from({ length: 8 }, (_, i) => `fila ${i + 1}: sin fecha`);
        expect(notifyImportResult({ status: 'imported', positions_imported: 1, row_errors: errors })).toBe(true);
        await flush();
        const [title, opts] = t.warning.mock.calls[0];
        expect(title).toMatch(/^8 filas con avisos\. Primera: fila 1: sin fecha/);
        expect(opts.description).toMatch(/3 avisos más$/);
    });
    it('un rechazo sin motivo no muestra el estado interno en inglés', async () => {
        expect(notifyImportResult({ status: 'rejected' })).toBe(false);
        await flush();
        const [msg] = t.error.mock.calls[0];
        expect(msg).not.toMatch(/rejected/);
        expect(msg).toMatch(/La importación no se completó/);
    });
    it('un rechazo con motivo muestra el motivo del backend', async () => {
        notifyImportResult({ status: 'rejected', message: 'Token Flex caducado' });
        await flush();
        expect(t.error.mock.calls[0][0]).toBe('Token Flex caducado');
    });
});
