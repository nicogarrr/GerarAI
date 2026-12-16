import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import {
  InvestorDiscoverPanel, InvestorProfileActions, InvestorProfileSettings,
} from '@/components/research/InvestorProfilePanel';

const api = vi.hoisted(() => ({
  copyInvestorPortfolio: vi.fn(), followInvestor: vi.fn(), unfollowInvestor: vi.fn(),
  getDiscoverProfiles: vi.fn(), getFollowingProfiles: vi.fn(), getMyProfileSettings: vi.fn(),
  updateMyProfileSettings: vi.fn(),
}));
vi.mock('@/lib/actions/investor-profile.actions', () => api);
vi.mock('@/lib/i18n/client', () => ({
  useT: () => (key: string) => key,
  useFormat: () => ({ formatNumber: String }),
}));

const settings = { username: 'inversor', bio: '', profile_public: false, portfolio_public: false, exists: false };
const ana = { username: 'ana', mine: false, followers: 2, following: false, portfolio_public: false };
const empty = { ok: true, data: [] };
const label = (name: string) => 'research.investorProfile.' + name;

beforeEach(() => {
  vi.resetAllMocks();
  api.getDiscoverProfiles.mockResolvedValue(empty);
  api.getFollowingProfiles.mockResolvedValue(empty);
});

it.each(['respuesta', 'rechazo'])('ajustes: un fallo (%s) no pide inventar un alias y permite recuperar', async (kind) => {
  if (kind === 'respuesta') api.getMyProfileSettings.mockResolvedValueOnce({ ok: false });
  else api.getMyProfileSettings.mockRejectedValueOnce(new Error('interno'));
  api.getMyProfileSettings.mockResolvedValueOnce({ ok: true, data: settings });
  render(<InvestorProfileSettings />);
  expect(screen.getByRole('status')).toHaveTextContent('common.states.loading');
  expect(await screen.findByRole('alert')).toHaveTextContent(label('unavailable'));
  expect(screen.queryByText(label('usernameNeeded'))).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
  expect(await screen.findByRole('textbox')).toHaveValue('');
  expect(screen.getByRole('checkbox', { name: label('profilePublic') })).not.toBeChecked();
  expect(screen.getByRole('checkbox', { name: label('portfolioPublic') })).toBeDisabled();
  expect(api.updateMyProfileSettings).not.toHaveBeenCalled();
});

it('solo sugiere un nombre cuando se ha confirmado que no existe', async () => {
  api.getMyProfileSettings.mockResolvedValueOnce({ ok: true, data: { ...settings, username: null } });
  render(<InvestorProfileSettings />);
  expect(await screen.findByText(label('usernameNeeded'))).toBeVisible();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('mantiene la bio y el cierre de cartera ante fallo y al reabrir el perfil', async () => {
  api.getMyProfileSettings.mockResolvedValueOnce({
    ok: true, data: { ...settings, profile_public: true, portfolio_public: true },
  });
  api.updateMyProfileSettings.mockRejectedValueOnce(new Error('interno'));
  render(<InvestorProfileSettings />);
  const bio = await screen.findByRole('textbox');
  fireEvent.change(bio, { target: { value: 'Mi bio' } });
  const visibility = screen.getByRole('checkbox', { name: label('profilePublic') });
  fireEvent.click(visibility);
  fireEvent.click(visibility);
  expect(screen.getByRole('checkbox', { name: label('portfolioPublic') })).not.toBeChecked();
  const save = screen.getByRole('button', { name: label('save') });
  fireEvent.click(save);
  expect(await screen.findByRole('alert')).not.toHaveTextContent('interno');
  expect(save).toBeEnabled();
  expect(bio).toHaveValue('Mi bio');
  expect(api.updateMyProfileSettings).toHaveBeenCalledExactlyOnceWith({
    bio: 'Mi bio', profile_public: true, portfolio_public: false,
  });
});

it('un fallo en Seguidos no oculta Descubrir; se recupera sin publicar ni seguir', async () => {
  api.getDiscoverProfiles.mockResolvedValue({ ok: true, data: [ana] });
  api.getFollowingProfiles.mockRejectedValueOnce(new Error('red'));
  render(<InvestorDiscoverPanel />);
  expect(await screen.findByText('@ana')).toBeVisible();
  expect(screen.getByText(label('unavailable'))).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
  expect(await screen.findByText(label('followingEmpty'))).toBeVisible();
  expect(api.followInvestor).not.toHaveBeenCalled();
});

it('un inversor seguido aparece una sola vez y su bloqueo no toca al resto', async () => {
  const follow = { ...ana, following: true };
  api.getDiscoverProfiles.mockResolvedValue({ ok: true, data: [follow, { ...ana, username: 'otra' }] });
  api.getFollowingProfiles.mockResolvedValue({ ok: true, data: [follow] });
  let settle!: (result: unknown) => void;
  api.unfollowInvestor.mockReturnValueOnce(new Promise(resolve => { settle = resolve; }));
  render(<InvestorDiscoverPanel />);
  // Descubrir no repite a quien ya sigues: una sola fila y un solo botón.
  const buttons = await screen.findAllByRole('button', { name: label('unfollow') });
  expect(buttons).toHaveLength(1);
  expect(screen.getAllByText('@ana')).toHaveLength(1);
  fireEvent.click(buttons[0]);
  expect(buttons[0]).toBeDisabled();
  expect(screen.getByRole('button', { name: label('follow') })).toBeEnabled();
  fireEvent.click(buttons[0]);
  await act(async () => settle({ ok: false, status: 422, message: 'El perfil ha cambiado.' }));
  expect(screen.getByRole('alert')).toHaveTextContent('El perfil ha cambiado.');
  expect(buttons[0]).toBeEnabled();
  expect(api.unfollowInvestor).toHaveBeenCalledExactlyOnceWith('ana');
});

it('el detalle respeta la respuesta de seguimiento, explica la copia fallida y desbloquea tras un rechazo', async () => {
  api.followInvestor.mockResolvedValueOnce({ ok: true, data: { followed: false } });
  api.copyInvestorPortfolio.mockResolvedValueOnce({ ok: false, status: 409, message: 'Sin símbolos para copiar.' })
    .mockRejectedValueOnce(new Error('interno'));
  render(<InvestorProfileActions username="ana" initialFollowing={false} canCopy />);
  const follow = screen.getByRole('button', { name: label('follow') });
  fireEvent.click(follow);
  await waitFor(() => expect(follow).toBeEnabled());
  expect(follow).toHaveTextContent(label('follow'));
  const copy = screen.getByRole('button', { name: label('copy') });
  fireEvent.click(copy);
  expect(await screen.findByRole('alert')).toHaveTextContent('Sin símbolos para copiar.');
  fireEvent.click(copy);
  expect(await screen.findByRole('alert')).not.toHaveTextContent('interno');
  expect(copy).toBeEnabled();
  expect(api.copyInvestorPortfolio).toHaveBeenCalledTimes(2);
});

it('no mezcla dos recargas si la respuesta anterior llega al final', async () => {
  const other = { ...ana, username: 'otra' };
  const initial = { ok: true, data: [ana, other] };
  const following = { ok: true, data: [ana, other].map((row) => ({ ...row, following: true })) };
  let release!: (value: unknown) => void;
  api.getDiscoverProfiles.mockResolvedValueOnce(initial)
    .mockReturnValueOnce(new Promise(resolve => { release = resolve; }))
    .mockResolvedValueOnce(following);
  api.followInvestor.mockResolvedValue({ ok: true, data: { followed: true } });
  render(<InvestorDiscoverPanel />);
  const buttons = await screen.findAllByRole('button', { name: label('follow') });
  fireEvent.click(buttons[0]);
  await waitFor(() => expect(api.getDiscoverProfiles).toHaveBeenCalledTimes(2));
  fireEvent.click(buttons[1]);
  await waitFor(() => expect(screen.getAllByRole('button', { name: label('unfollow') })).toHaveLength(2));
  await act(async () => release(initial));
  expect(screen.getAllByRole('button', { name: label('unfollow') })).toHaveLength(2);
  expect(api.followInvestor).toHaveBeenCalledTimes(2);
});
