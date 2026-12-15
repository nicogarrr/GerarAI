import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { CommunityCommentReport } from '@/components/research/CommunityCommentReport';
import { CommunityCommentReview } from '@/components/research/CommunityCommentReview';
import { LocaleProvider } from '@/lib/i18n/client';

const { report, review, decide } = vi.hoisted(() => ({ report: vi.fn(), review: vi.fn(), decide: vi.fn() }));
vi.mock('@/lib/actions/community-comment-review.actions', () => ({
  reportUploadedComment: report, getUploadedCommentReview: review, decideUploadedComment: decide,
}));

const row = { id: 8, publication_id: 7, body: 'Opinión', status: 'visible' as const,
  reports: { spam: 1 }, created_at: '2026-03-04T12:00:00Z' };
const initial = { ok: true as const, data: { items: [row], next_after_id: null } };
const button = (name: string) => screen.getByRole('button', { name });

beforeEach(() => vi.resetAllMocks());

it('CT-12: no envía al desplegar, permite cancelar con Escape y recupera el foco', () => {
  render(<CommunityCommentReport publicationId={7} commentId={8} author="lector" />);
  fireEvent.click(button('Reportar comentario de @lector'));
  const select = screen.getByRole('combobox');
  expect(select).toHaveFocus();
  expect(button('Reportar')).toBeDisabled();
  fireEvent.keyDown(select, { key: 'Escape' });
  expect(button('Reportar comentario de @lector')).toHaveFocus();
  expect(report).not.toHaveBeenCalled();
});

it('conserva el motivo tras el fallo y evita repetir un envío en curso', async () => {
  report.mockRejectedValueOnce(new Error('interno'));
  render(<CommunityCommentReport publicationId={7} commentId={8} author="lector" />);
  fireEvent.click(button('Reportar comentario de @lector'));
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'datos_falsos' } });
  fireEvent.click(button('Reportar'));
  expect(await screen.findByRole('alert')).not.toHaveTextContent('interno');
  expect(screen.getByRole('combobox')).toHaveValue('datos_falsos');
  expect(report).toHaveBeenCalledOnce();
  let resolve!: (value: unknown) => void;
  report.mockReturnValueOnce(new Promise(done => { resolve = done; }));
  const form = button('Reportar').closest('form')!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(report).toHaveBeenCalledTimes(2);
  expect(button('Cancelar')).toBeDisabled();
  await act(async () => resolve({ ok: true, data: { reported: true } }));
  expect(screen.getByRole('status')).toHaveFocus();
  expect(report).toHaveBeenLastCalledWith(7, 8, 'datos_falsos');
});

it('retirar exige confirmación; al cancelar y al confirmar el foco no se pierde', async () => {
  decide.mockResolvedValueOnce({ ok: true, data: { id: 8, status: 'removed' } });
  render(<CommunityCommentReview initial={initial} />);
  fireEvent.click(button('Retirar'));
  expect(button('Sí, retirar')).toHaveFocus();
  fireEvent.click(button('Cancelar'));
  expect(button('Retirar')).toHaveFocus();
  expect(decide).not.toHaveBeenCalled();
  fireEvent.click(button('Retirar'));
  fireEvent.click(button('Sí, retirar'));
  expect(await screen.findByRole('status')).toHaveFocus();
  expect(decide).toHaveBeenCalledExactlyOnceWith(8, 'remove');
  expect(screen.queryByText('Opinión')).toBeNull();
  expect(screen.getByText('No hay reportes pendientes en las tesis subidas.')).toBeInTheDocument();
});

it('un rechazo no retira la fila ni duplica la decisión; si se pierde el permiso, oculta la cola', async () => {
  decide.mockRejectedValueOnce(new Error('interno'));
  review.mockResolvedValueOnce({ ok: false, status: 403, message: 'Sin permiso' });
  render(<CommunityCommentReview initial={initial} />);
  const keep = button('Mantener visible');
  fireEvent.click(keep);
  fireEvent.click(keep);
  expect(await screen.findByRole('alert')).toHaveFocus();
  expect(screen.getByText('Opinión')).toBeInTheDocument();
  expect(decide).toHaveBeenCalledExactlyOnceWith(8, 'restore');
  fireEvent.click(button('Actualizar cola'));
  await waitFor(() => expect(screen.queryByText('Opinión')).toBeNull());
  expect(screen.getByRole('alert')).toHaveTextContent('Sin permiso');
  expect(screen.queryByText('No hay reportes pendientes en las tesis subidas.')).toBeNull();
  expect(review).toHaveBeenCalledExactlyOnceWith('pending', 0);
});

it('pagina con el cursor aunque se haya resuelto la última fila local; restaurar solo aparece en retirados', async () => {
  review.mockResolvedValueOnce({ ok: true, data: { items: [{ ...row, id: 11, body: 'Otra' }], next_after_id: null } });
  review.mockResolvedValueOnce({ ok: true, data: { items: [{ ...row, status: 'removed' }], next_after_id: null } });
  decide.mockResolvedValue({ ok: true, data: { id: 8, status: 'visible' } });
  render(<CommunityCommentReview initial={{ ok: true, data: { items: [row], next_after_id: 8 } }} />);
  fireEvent.click(button('Mantener visible'));
  await screen.findByRole('status');
  expect(screen.queryByText('No hay reportes pendientes en las tesis subidas.')).toBeNull();
  fireEvent.click(button('Ver más comentarios'));
  expect((await screen.findByText('Otra')).closest('li')).toHaveFocus();
  expect(review).toHaveBeenNthCalledWith(1, 'pending', 8);
  fireEvent.click(button('Retirados'));
  await screen.findByText('Opinión');
  expect(review).toHaveBeenNthCalledWith(2, 'removed', 0);
  expect(screen.queryByText('Otra')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Retirar' })).toBeNull();
  fireEvent.click(button('Restaurar'));
  await screen.findByText('No hay comentarios retirados por moderación.');
  expect(decide).toHaveBeenNthCalledWith(2, 8, 'restore');
});

it('en inglés permite volver a cargar una cola que falló sin fingir un vacío', async () => {
  review.mockResolvedValueOnce(initial);
  render(<LocaleProvider locale="en">
    <CommunityCommentReview initial={{ ok: false, status: 503, message: 'Offline' }} />
  </LocaleProvider>);
  expect(screen.getByRole('alert')).toHaveTextContent('Offline');
  expect(screen.queryByText('No pending reports on uploaded theses.')).toBeNull();
  fireEvent.click(button('Refresh queue'));
  expect(await screen.findByText('Opinión')).toBeInTheDocument();
  expect(button('Keep visible')).toBeEnabled();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('al fallar una pestaña conserva el destino de recarga sin enseñar la cola anterior', async () => {
  review.mockRejectedValueOnce(new Error('interno'));
  review.mockResolvedValueOnce({ ok: true, data: { items: [], next_after_id: null } });
  render(<CommunityCommentReview initial={initial} />);
  fireEvent.click(button('Retirados'));
  await screen.findByRole('alert');
  expect(button('Retirados')).toHaveAttribute('aria-pressed', 'true');
  expect(screen.queryByText('Opinión')).toBeNull();
  fireEvent.click(button('Actualizar cola'));
  await screen.findByText('No hay comentarios retirados por moderación.');
  expect(review.mock.calls).toEqual([['removed', 0], ['removed', 0]]);
  expect(decide).not.toHaveBeenCalled();
});
