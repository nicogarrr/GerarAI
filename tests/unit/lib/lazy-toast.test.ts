import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
    warning: vi.fn(),
  },
}));

import { toast } from 'sonner';
import { lazyToast } from '@/lib/lazy-toast';

async function flush() {
  // La fachada resuelve import('sonner') y luego ejecuta la llamada.
  await vi.waitFor(() => {
    expect(
      vi.mocked(toast.success).mock.calls.length +
      vi.mocked(toast.error).mock.calls.length +
      vi.mocked(toast.info).mock.calls.length +
      vi.mocked(toast.warning).mock.calls.length,
    ).toBeGreaterThan(0);
  });
}

describe('lazyToast', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('error muestra el toast con mensaje y opciones sin bloquear al llamador', async () => {
    expect(() => lazyToast.error('Fallo', { description: 'detalle' })).not.toThrow();
    await flush();
    expect(toast.error).toHaveBeenCalledWith('Fallo', { description: 'detalle' });
  });

  it('si la descarga de sonner falla, el siguiente toast reintenta la importación', async () => {
    vi.resetModules();
    vi.doMock('sonner', () => {
      throw new Error('fallo de red');
    });
    const { lazyToast: lt } = await import('@/lib/lazy-toast');
    // El primer toast no rompe la acción del usuario aunque falle la descarga.
    expect(() => lt.error('primero')).not.toThrow();
    await vi.dynamicImportSettled();
    for (let i = 0; i < 5; i += 1) await Promise.resolve();
    const good = { toast: { error: vi.fn(), success: vi.fn(), info: vi.fn(), warning: vi.fn() } };
    vi.doMock('sonner', () => good);
    lt.error('segundo');
    await vi.waitFor(() => expect(good.toast.error).toHaveBeenCalledWith('segundo'));
    // El módulo queda en caché: el tercero no vuelve a importar.
    lt.error('tercero');
    await vi.waitFor(() => expect(good.toast.error).toHaveBeenCalledWith('tercero'));
  });

  it('success/info/warning llegan a sonner', async () => {
    lazyToast.success('ok');
    lazyToast.info('info');
    lazyToast.warning('aviso');
    await vi.waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith('ok');
      expect(toast.info).toHaveBeenCalledWith('info');
      expect(toast.warning).toHaveBeenCalledWith('aviso');
    });
  });
});
