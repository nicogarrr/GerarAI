import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LocaleProvider } from '@/lib/i18n/client';
import { ThesisModerationQueue } from '@/components/research/ThesisModerationQueue';
import type { ThesisModerationItem } from '@/lib/actions/thesis-community.actions';

const actions = vi.hoisted(() => ({ moderateThesisComment: vi.fn() }));
vi.mock('@/lib/actions/thesis-community.actions', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/lib/actions/thesis-community.actions')>();
  return { ...original, ...actions };
});

const items: ThesisModerationItem[] = [
  { id: 4, body: 'Comentario oculto.', company_id: 12, hidden_reason: 'reports', reports: { spam: 2, abuso: 1 } },
  { id: 5, body: 'Otro oculto.', company_id: 30, hidden_reason: 'reports', reports: {} },
];

function renderQueue(list = items, locale: 'es' | 'en' = 'es') {
  return render(<LocaleProvider locale={locale}><ThesisModerationQueue items={list} /></LocaleProvider>);
}

beforeEach(() => vi.clearAllMocks());

describe('Cola de moderación del propietario', () => {
  it('lista ocultos con empresa y motivos agregados, sin datos de usuarios', () => {
    renderQueue();
    const row = screen.getByTestId('thesis-moderation-4');
    expect(row.textContent).toContain('Comentario oculto.');
    expect(row.textContent).toContain('Empresa #12');
    expect(row.textContent).toContain('Spam 2');
    expect(row.textContent).toContain('Abuso 1');
    expect(row.textContent).not.toMatch(/Inversor|tenant|user/i);
  });

  it('cola vacía lo dice', () => {
    renderQueue([]);
    expect(screen.getByTestId('thesis-moderation-empty').textContent).toBe('No hay comentarios ocultos.');
  });

  it('restaurar llama a la acción y quita la fila', async () => {
    actions.moderateThesisComment.mockResolvedValue({ ok: true, data: { id: 4, status: 'visible' } });
    renderQueue();
    fireEvent.click(screen.getByTestId('thesis-moderation-restore-4'));
    await waitFor(() => expect(screen.queryByTestId('thesis-moderation-4')).toBeNull());
    expect(actions.moderateThesisComment).toHaveBeenCalledWith(4, 'restore');
    expect(screen.getByTestId('thesis-moderation-5')).toBeInTheDocument();
  });

  it('retirar pide confirmación antes de borrar', async () => {
    actions.moderateThesisComment.mockResolvedValue({ ok: true, data: { id: 5, status: 'removed' } });
    renderQueue();
    fireEvent.click(screen.getByTestId('thesis-moderation-remove-5'));
    expect(actions.moderateThesisComment).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('thesis-moderation-remove-yes-5'));
    await waitFor(() => expect(screen.queryByTestId('thesis-moderation-5')).toBeNull());
    expect(actions.moderateThesisComment).toHaveBeenCalledWith(5, 'remove');
  });

  it('un error del backend se muestra y la fila se queda', async () => {
    actions.moderateThesisComment.mockResolvedValue({ ok: false, status: 403, message: 'Solo el propietario modera.' });
    renderQueue();
    fireEvent.click(screen.getByTestId('thesis-moderation-restore-4'));
    await waitFor(() => expect(screen.getByTestId('thesis-moderation-error').textContent).toContain('Solo el propietario'));
    expect(screen.getByTestId('thesis-moderation-4')).toBeInTheDocument();
  });

  it('motivo desconocido cae en "Otro" y cancelar retirar vuelve al botón', () => {
    renderQueue([{ id: 7, body: 'x', company_id: 1, hidden_reason: null, reports: { raro: 4 } }]);
    expect(screen.getByTestId('thesis-moderation-7').textContent).toContain('Otro 4');
    fireEvent.click(screen.getByTestId('thesis-moderation-remove-7'));
    fireEvent.click(screen.getByText('Cancelar'));
    expect(screen.getByTestId('thesis-moderation-remove-7')).toBeInTheDocument();
  });

  it('401 al moderar pide iniciar sesión', async () => {
    actions.moderateThesisComment.mockResolvedValue({ ok: false, status: 401, message: 'Inicia sesion' });
    renderQueue();
    fireEvent.click(screen.getByTestId('thesis-moderation-restore-4'));
    await waitFor(() => expect(screen.getByTestId('thesis-moderation-error').textContent).toBe('Inicia sesión para participar.'));
  });

  it('todos los botones reservan 44px en todos los estados', () => {
    const { container } = renderQueue();
    const assertAll = () => {
      for (const button of Array.from(container.querySelectorAll('button'))) {
        expect(button.className).toMatch(/\bmin-h-11\b/);
      }
    };
    assertAll();
    fireEvent.click(screen.getByTestId('thesis-moderation-remove-4'));
    assertAll();
  });

  it('en inglés no queda castellano', () => {
    renderQueue(items, 'en');
    expect(screen.getByTestId('thesis-moderation-4').textContent).toContain('Company #12');
    expect(document.body.textContent).not.toMatch(/Restaurar|Retirar|Empresa/);
  });
});
