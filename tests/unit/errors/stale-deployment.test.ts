// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';

const reload = vi.hoisted(() => vi.fn());
vi.mock('@/lib/reload-page', () => ({ reloadPage: reload }));

import {
  isStaleDeploymentError,
  reloadOnceForStaleDeployment,
} from '@/lib/errors/stale-deployment';

beforeEach(() => {
  reload.mockReset();
  window.sessionStorage.clear();
});

describe('pestaña vieja tras despliegue', () => {
  it.each([
    'Failed to find Server Action "00b292497e0ccb0f54fe0da016fbb500f8653559ec". This request might be from an older or newer deployment.',
    'Server Action "obsolete-id" was not found on the server. \nRead more: https://nextjs.org/docs/messages/failed-to-find-server-action',
    'ChunkLoadError: Loading chunk 123 failed',
  ])('detecta %s', (message) => {
    expect(isStaleDeploymentError(new Error(message))).toBe(true);
  });

  it('no confunde un error normal', () => {
    expect(isStaleDeploymentError(new Error('boom'))).toBe(false);
    expect(isStaleDeploymentError(new Error('Account was not found on the server.'))).toBe(false);
    expect(reloadOnceForStaleDeployment(new Error('boom'))).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });

  it('recarga una sola vez por ventana, sin bucle', () => {
    const error = new Error('Failed to find Server Action "x"');
    expect(reloadOnceForStaleDeployment(error)).toBe(true);
    expect(reloadOnceForStaleDeployment(error)).toBe(false);
    expect(reload).toHaveBeenCalledTimes(1);
  });
});
