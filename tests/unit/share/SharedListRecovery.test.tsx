import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import { SharedListCopyButton } from '@/components/research/SharedListCopyButton';
import { SharedListsPanel } from '@/components/research/SharedListsPanel';

const api = vi.hoisted(() => ({
  copySharedList: vi.fn(), createSharedList: vi.fn(), revokeSharedList: vi.fn(),
  getMySharedLists: vi.fn(), getCommunityLists: vi.fn(),
}));
vi.mock('@/lib/actions/shared-lists.actions', () => api);
vi.mock('@/lib/i18n/client', () => ({
  useT: () => (key: string) => key,
  useFormat: () => ({ formatNumber: String }),
}));

const label = (name: string) => 'research.sharedLists.' + name;
const empty = { ok: true, data: [] };
const list = {
  id: 21, revoked: false, title: 'Favoritas', author: 'ana', mine: true, items: [],
  created_at: '2026-03-04', description: '', kind: 'watchlist',
};

beforeEach(() => {
  vi.resetAllMocks();
  api.getMySharedLists.mockResolvedValue(empty);
  api.getCommunityLists.mockResolvedValue(empty);
});

it('401: ofrece iniciar sesión sin incluir el token ni repetir la copia', async () => {
  api.copySharedList.mockResolvedValueOnce({ ok: false, status: 401 });
  render(<SharedListCopyButton token="gls_fixture" />);
  fireEvent.click(screen.getByRole('button'));
  const login = await screen.findByRole('link', { name: 'landing.header.signIn' });
  expect(login).toHaveAttribute('href', '/sign-in');
  expect(login).toHaveAttribute('rel', expect.stringContaining('noreferrer'));
  expect(login).toHaveAttribute('target', '_blank');
  expect(document.body.innerHTML).not.toContain('gls_fixture');
  expect(api.copySharedList).toHaveBeenCalledExactlyOnceWith('gls_fixture');
});

it('diferencia un enlace revocado, el motivo de negocio y una caída del transporte', async () => {
  api.copySharedList.mockResolvedValueOnce({ ok: false, status: 404 })
    .mockResolvedValueOnce({ ok: false, status: 422, message: 'Límite de seguimiento.' })
    .mockRejectedValueOnce(new Error('interno'))
    .mockResolvedValueOnce({ ok: true, data: { added: 2, already: 1 } });
  render(<SharedListCopyButton token="gls_fixture" />);
  const copy = screen.getByRole('button');
  fireEvent.click(copy);
  expect(await screen.findByRole('alert')).toHaveTextContent(label('notFound'));
  fireEvent.click(copy);
  expect(await screen.findByRole('alert')).toHaveTextContent('Límite de seguimiento.');
  fireEvent.click(copy);
  expect(await screen.findByRole('alert')).not.toHaveTextContent('interno');
  expect(copy).toBeEnabled();
  fireEvent.click(copy);
  expect(await screen.findByText(label('copiedToWatchlist'))).toBeVisible();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('una copia pendiente ignora el segundo clic', async () => {
  let finish!: (value: unknown) => void;
  api.copySharedList.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  render(<SharedListCopyButton token="gls_fixture" />);
  const button = screen.getByRole('button');
  fireEvent.click(button);
  fireEvent.click(button);
  expect(button).toBeDisabled();
  await act(async () => finish({ ok: true, data: { added: 0, already: 1 } }));
  expect(button).toBeEnabled();
  expect(api.copySharedList).toHaveBeenCalledTimes(1);
});

it('si falla la biblioteca, la lista propia sigue disponible y permite reintentar la lectura', async () => {
  api.getMySharedLists.mockResolvedValue({ ok: true, data: [list] });
  api.getCommunityLists.mockRejectedValueOnce(new Error('offline'));
  render(<SharedListsPanel />);
  expect(await screen.findByText('Favoritas')).toBeVisible();
  expect(screen.getByText(label('unavailable'))).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
  // Biblioteca vacía junto a tus listas: la subsección no se anuncia
  // (vacío sin siguiente paso) y tu lista aparece una sola vez.
  await waitFor(() => expect(screen.queryByText(label('unavailable'))).toBeNull());
  expect(screen.queryByText(label('libraryEmpty'))).toBeNull();
  expect(screen.getAllByText('Favoritas')).toHaveLength(1);
  expect(api.createSharedList).not.toHaveBeenCalled();
  expect(api.revokeSharedList).not.toHaveBeenCalled();
});

it('conserva el título si falla el alta y retira el acceso de copia al revocar la lista recién creada', async () => {
  api.getMySharedLists.mockResolvedValueOnce(empty).mockResolvedValueOnce({ ok: true, data: [list] })
    .mockResolvedValueOnce({ ok: true, data: [{ ...list, revoked: true }] });
  api.createSharedList.mockRejectedValueOnce(new Error('interno'))
    .mockResolvedValueOnce({ ok: true, data: { ...list, token: 'gls_fixture' } });
  api.revokeSharedList.mockResolvedValueOnce({ ok: true, data: { id: 21, revoked: true } });
  render(<SharedListsPanel />);
  await screen.findByText(label('emptyMine'));
  fireEvent.click(screen.getByText(label('create'), { selector: 'summary' }));
  const title = screen.getByLabelText(label('titleLabel'));
  fireEvent.change(title, { target: { value: 'Favoritas' } });
  const create = screen.getByRole('button', { name: label('create') });
  fireEvent.click(create);
  expect(await screen.findByRole('alert')).not.toHaveTextContent('interno');
  expect(title).toHaveValue('Favoritas');
  expect(create).toBeEnabled();
  fireEvent.click(create);
  await screen.findByText(label('copyLink'));
  fireEvent.click(await screen.findByRole('button', { name: label('revoke') }));
  await waitFor(() => expect(screen.queryByText(label('copyLink'))).toBeNull());
  expect(screen.queryByText(label('openList'))).toBeNull();
  expect(document.body.innerHTML).not.toContain('gls_fixture');
  expect(api.revokeSharedList).toHaveBeenCalledExactlyOnceWith(21);
});

it('revocar retira la URL ya entregada y no la ofrece para copiar aunque no se vuelva a crear', async () => {
  api.getMySharedLists.mockResolvedValueOnce(empty).mockResolvedValueOnce({ ok: true, data: [list] })
    .mockResolvedValueOnce({ ok: true, data: [{ ...list, revoked: true }] });
  api.createSharedList.mockResolvedValueOnce({ ok: true, data: { ...list, token: 'gls_fixture' } });
  api.revokeSharedList.mockResolvedValueOnce({ ok: true, data: { id: 21, revoked: true } });
  render(<SharedListsPanel />);
  await screen.findByText(label('emptyMine'));
  fireEvent.click(screen.getByText(label('create'), { selector: 'summary' }));
  fireEvent.change(screen.getByLabelText(label('titleLabel')), { target: { value: 'Favoritas' } });
  fireEvent.click(screen.getByRole('button', { name: label('create') }));
  await screen.findByText(label('copyLink'));
  fireEvent.click(await screen.findByRole('button', { name: label('revoke') }));
  await screen.findByText(label('revoked'));
  expect(document.body.innerHTML).not.toContain('gls_fixture');
});
