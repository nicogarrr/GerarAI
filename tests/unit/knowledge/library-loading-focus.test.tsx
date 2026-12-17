import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import Loading from '@/app/(root)/knowledge/loading';
import { DEGRADED_TIMEOUT_MS } from '@/lib/ui/degraded-timeout';

const { refresh } = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));

afterEach(() => vi.useRealTimers());

it('conserva el destino del salto y el foco al pasar de carga a reintento', async () => {
  const view = await Loading();
  vi.useFakeTimers();
  render(view);
  const target = screen.getByRole('main');
  expect(target).toHaveAttribute('id', 'content');
  expect(target).toHaveAttribute('tabindex', '-1');
  expect(screen.getByRole('status')).toBeInTheDocument();
  target.focus();
  expect(target).toHaveFocus();

  act(() => vi.advanceTimersByTime(DEGRADED_TIMEOUT_MS));
  expect(screen.getByRole('main')).toBe(target);
  expect(target).toHaveFocus();
  expect(screen.queryByRole('status')).not.toBeInTheDocument();
  expect(target).toContainElement(screen.getByRole('alert'));
  fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
  expect(refresh).toHaveBeenCalledOnce();
});
