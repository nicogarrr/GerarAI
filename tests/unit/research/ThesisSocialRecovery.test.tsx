import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import { ThesisSocialInbox } from '@/components/research/ThesisSocialInbox';
import { ThesisSocialPanel } from '@/components/research/ThesisSocialPanel';
import type { ThesisSocialOverview, ThesisSocialState } from '@/lib/actions/thesis-social.actions';

const api = vi.hoisted(() => ({
  createThesisCollection: vi.fn(),
  addThesisToCollection: vi.fn(),
  subscribeThesisUpdates: vi.fn(),
  markThesisNotificationsRead: vi.fn(),
  deleteThesisCollection: vi.fn(),
}));
vi.mock('@/lib/actions/thesis-social.actions', () => api);
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/i18n/client', () => ({
  useT: () => (key: string) => key,
  useFormat: () => ({ formatUserDateTime: String }),
}));

const state: ThesisSocialState = {
  ticker: 'NVDA', thesis_version_id: 1, version: 3, subscribed: false, collections: [],
  fork: null, proposals: [], history: [],
};
const overview: ThesisSocialOverview = {
  unread: 1, subscriptions: [], notifications: [], public_collections: [],
  collections: [{
    id: 8, name: 'Favoritas', description: '', visibility: 'private', mine: true,
    author: null, items: [], created_at: '2026-03-01',
  }],
};

beforeEach(() => { vi.resetAllMocks(); });

it.each(['subscriptions', 'public_collections', 'notifications', 'collections'])(
  'falta %s: ofrece el estado no disponible y se recupera con datos completos',
  (key) => {
    const { rerender } = render(<ThesisSocialInbox overview={{ ...overview, [key]: undefined }} />);
    expect(screen.getByTestId('thesis-social-inbox-unavailable')).toBeVisible();
    rerender(<ThesisSocialInbox overview={overview} />);
    expect(screen.getByText('Favoritas')).toBeVisible();
  },
);

it('una colección incompleta no tumba la página', () => {
  const incomplete = { ...overview.collections[0], items: null } as unknown as ThesisSocialOverview['collections'][number];
  render(<ThesisSocialInbox overview={{ ...overview, public_collections: [incomplete] }} />);
  expect(screen.getByTestId('thesis-social-inbox-unavailable')).toBeVisible();
});

it('si falla el marcado no borra el contador ni bloquea otras acciones', async () => {
  api.markThesisNotificationsRead.mockRejectedValueOnce(new Error('detalle privado'));
  render(<ThesisSocialInbox overview={overview} />);
  const button = screen.getByTestId('thesis-notifications-mark-read');
  fireEvent.click(button);
  expect(await screen.findByRole('alert')).toHaveTextContent('ui.rootError.unexpected');
  expect(button).toBeEnabled();
  expect(screen.getByTestId('thesis-collection-delete-8')).toBeEnabled();
  expect(api.markThesisNotificationsRead).toHaveBeenCalledTimes(1);
});

it('si falla el borrado, la colección permanece y se puede reintentar', async () => {
  api.deleteThesisCollection.mockRejectedValueOnce(new Error('offline'));
  render(<ThesisSocialInbox overview={overview} />);
  const button = screen.getByTestId('thesis-collection-delete-8');
  fireEvent.click(button);
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(button).toBeEnabled();
  expect(screen.getByText('Favoritas')).toBeVisible();
});

it('si falla guardar tras crear, solo reintenta añadir la tesis a la colección existente', async () => {
  api.createThesisCollection.mockResolvedValueOnce({ ok: true, data: overview.collections[0] });
  api.addThesisToCollection.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ ok: true });
  render(<ThesisSocialPanel ticker="NVDA" state={state} />);
  const input = screen.getByLabelText('ui.thesisSocial.collectionName');
  fireEvent.change(input, { target: { value: 'Favoritas' } });
  fireEvent.click(screen.getByTestId('thesis-social-create-collection'));
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(input).toHaveValue('');
  const collection = screen.getByTestId('thesis-social-collection-8');
  expect(collection).toHaveAttribute('aria-pressed', 'false');
  fireEvent.click(collection);
  await waitFor(() => expect(collection).toHaveAttribute('aria-pressed', 'true'));
  expect(screen.queryByRole('alert')).toBeNull();
  expect(api.createThesisCollection).toHaveBeenCalledTimes(1);
  expect(api.addThesisToCollection).toHaveBeenCalledTimes(2);
  expect(api.addThesisToCollection).toHaveBeenLastCalledWith('NVDA', 8);
});

it('un rechazo no finge una suscripción ni impide repetirla', async () => {
  api.subscribeThesisUpdates.mockRejectedValueOnce(new Error('offline'));
  render(<ThesisSocialPanel ticker="NVDA" state={state} />);
  const subscribe = screen.getByTestId('thesis-social-subscribe');
  fireEvent.click(subscribe);
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(subscribe).toHaveAttribute('aria-pressed', 'false');
  expect(subscribe).toBeEnabled();
});


it('el enlace de notificación siempre se distingue, incluso sin hover ni color', () => {
  render(<ThesisSocialInbox overview={{ ...overview, notifications: [
    { id: 1, kind: 'author_forum_post', title: 'Nuevo comentario en NVDA', body: '', ticker: 'NVDA', thesis_version_id: null, read: true, created_at: '2026-12-15T10:30:00Z' },
  ] }} />);
  const link = screen.getByRole('link', { name: 'Nuevo comentario en NVDA' });
  expect(link).toHaveAttribute('href', '/research/NVDA/foro');
  expect(link).toHaveClass('min-h-11', 'underline', 'text-teal-300');
});

it.each(['forum_reply', 'author_forum_post'])('el aviso %s lleva al mensaje del foro, no al id del aviso', (kind) => {
  render(<ThesisSocialInbox overview={{ ...overview, notifications: [
    { id: 21, kind, title: 'Mensaje del foro', body: 'Opinión', ticker: 'BRK.B', forum_post_id: 803,
      thesis_version_id: null, read: false, created_at: '2026-12-15T10:30:00Z' },
  ] }} />);
  expect(screen.getByRole('link', { name: 'Mensaje del foro' })).toHaveAttribute('href', '/research/BRK.B/foro?comentario=803');
});

it.each([null, -1, 0, 3.2, 2_147_483_648])('un aviso sin mensaje vigente (%s) no abre otro destino', (id) => {
  render(<ThesisSocialInbox overview={{ ...overview, notifications: [
    { id: 21, kind: 'forum_reply', title: 'Mensaje no disponible', body: '', ticker: 'NVDA', forum_post_id: id,
      thesis_version_id: null, read: false, created_at: '2026-12-15T10:30:00Z' },
  ] }} />);
  expect(screen.getByText('Mensaje no disponible')).toBeVisible();
  expect(screen.queryByRole('link', { name: 'Mensaje no disponible' })).toBeNull();
});

it('nunca trata una referencia de tesis como comentario del foro de la cotizada', () => {
  render(<ThesisSocialInbox overview={{ ...overview, notifications: [
    { id: 21, kind: 'author_comment', title: 'Comentario en una tesis', body: 'Opinión', ticker: 'NVDA',
      forum_post_id: 99, thesis_version_id: 100, read: true, created_at: '2026-12-15T10:30:00Z' },
  ] }} />);
  expect(screen.getByRole('link', { name: 'Comentario en una tesis' })).toHaveAttribute('href', '/research/NVDA/tesis');
});

it('al recibir una bandeja nueva retira el contenido moderado y actualiza las listas y el contador', () => {
  const post = {
    id: 21, kind: 'forum_reply', title: 'Mensaje del foro', body: 'Opinión anterior', ticker: 'NVDA',
    forum_post_id: 803, thesis_version_id: null, read: false, created_at: '2026-12-15T10:30:00Z',
  };
  const { rerender } = render(<ThesisSocialInbox overview={{ ...overview, notifications: [post] }} />);
  expect(screen.getByText('Opinión anterior')).toBeVisible();
  rerender(<ThesisSocialInbox overview={{ ...overview, unread: 0, collections: [],
    notifications: [{ ...post, title: 'Mensaje retirado', body: '', read: true, forum_post_id: null }],
  }} />);
  expect(screen.queryByText('Opinión anterior')).toBeNull();
  expect(screen.queryByRole('link', { name: 'Mensaje del foro' })).toBeNull();
  expect(screen.getByText('Mensaje retirado')).toBeVisible();
  expect(screen.queryByText('Favoritas')).toBeNull();
  expect(screen.queryByTestId('thesis-notifications-mark-read')).toBeNull();
});

it.each(['read', 'delete', 'failure'])('una respuesta tardía (%s) no altera la bandeja nueva', async (action) => {
  let finish!: (value: unknown) => void;
  const response = new Promise((resolve) => { finish = resolve; });
  const apiCall = action === 'delete' ? api.deleteThesisCollection : api.markThesisNotificationsRead;
  apiCall.mockReturnValueOnce(response);
  const { rerender } = render(<ThesisSocialInbox overview={overview} />);
  fireEvent.click(screen.getByTestId(action === 'delete' ? 'thesis-collection-delete-8' : 'thesis-notifications-mark-read'));
  rerender(<ThesisSocialInbox overview={{ ...overview, unread: 2,
    collections: [{ ...overview.collections[0], name: 'Actualizada' }] }} />);
  await act(async () => {
    finish(action === 'failure' ? { ok: false, message: 'Respuesta anterior' } : { ok: true });
    await response;
  });
  expect(screen.getByTestId('thesis-notifications-mark-read')).toBeEnabled();
  expect(screen.getByText('Actualizada')).toBeVisible();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(apiCall).toHaveBeenCalledTimes(1);
});

it('las dos acciones confirmadas sobre la misma vista se conservan juntas', async () => {
  api.markThesisNotificationsRead.mockResolvedValueOnce({ ok: true });
  api.deleteThesisCollection.mockResolvedValueOnce({ ok: true });
  render(<ThesisSocialInbox overview={overview} />);
  fireEvent.click(screen.getByTestId('thesis-notifications-mark-read'));
  await waitFor(() => expect(screen.queryByTestId('thesis-notifications-mark-read')).toBeNull());
  fireEvent.click(screen.getByTestId('thesis-collection-delete-8'));
  await waitFor(() => expect(screen.queryByText('Favoritas')).toBeNull());
  expect(screen.queryByTestId('thesis-notifications-mark-read')).toBeNull();
});

it('no presenta como enlaces a la edición original el aviso de otro autor ni la versión de referencia', () => {
  const snapshot = { body: '', ticker: 'NVDA', thesis_version_id: 730, read: true, created_at: '2026-12-15T10:30:00Z' };
  render(<ThesisSocialInbox overview={{ ...overview, notifications: [
    { ...snapshot, id: 21, kind: 'author_thesis', title: '@ana publicó la tesis de NVDA (v3)' },
    { ...snapshot, id: 22, kind: 'thesis_update', title: 'Nueva versión de la tesis de NVDA (v4)' },
    { ...snapshot, id: 23, kind: 'thesis_update', title: 'Tesis no disponible', thesis_version_id: null },
  ] }} />);
  for (const label of ['@ana publicó la tesis de NVDA (v3)', 'Nueva versión de la tesis de NVDA (v4)', 'Tesis no disponible']) {
    expect(screen.getByText(label).closest('a')).toBeNull();
  }
  expect(screen.getByRole('link', { name: 'research.forum.hubOpenCompany NVDA' })).toHaveAttribute('href', '/research/NVDA');
  expect(screen.getByRole('link', { name: 'research.fichaCurrentThesis NVDA' })).toHaveAttribute('href', '/research/NVDA/tesis');
  expect(screen.getAllByRole('link')).toHaveLength(2);
});

it('separa la versión guardada o seguida del destino actual de la ficha', () => {
  const item = { ticker: 'PLTR', company_id: 9, saved_version: 4, thesis_version_id: 7, created_at: '2026-03-01' };
  render(<ThesisSocialInbox overview={{ ...overview,
    subscriptions: [{ ticker: 'NVDA', company_id: 8, baseline_version: 3, created_at: item.created_at }],
    collections: [{ ...overview.collections[0], items: [item] }],
    public_collections: [{ ...overview.collections[0], mine: false, id: 11,
      items: [{ ...item, ticker: 'MSFT', thesis_version_id: null }] }],
  }} />);
  for (const label of ['NVDA · v3', 'PLTR · v4', 'MSFT · v4']) {
    expect(screen.getByText(label).closest('a')).toBeNull();
  }
  expect(screen.getByRole('link', { name: 'research.fichaCurrentThesis NVDA' })).toHaveAttribute('href', '/research/NVDA/tesis');
  expect(screen.getByRole('link', { name: 'research.fichaCurrentThesis PLTR' })).toHaveAttribute('href', '/research/PLTR/tesis');
  expect(screen.getByRole('link', { name: 'research.forum.hubOpenCompany MSFT' })).toHaveAttribute('href', '/research/MSFT');
});

const liveState: ThesisSocialState = {
  ...state,
  subscribed: true,
  collections: [{ id: 8, name: 'Favoritas', contains: true, visibility: 'private' }],
  fork: { fork_thesis_version_id: 7, source_version: 3 },
  proposals: [{
    id: 5, title: 'Revisión', author: 'ana', body: 'Propuesta privada.', mine: false, section_key: null,
    status: 'pending', can_decide: true, decision_note: '', created_at: '2026-03-01', decided_at: null,
  }],
};

it('al refrescar desaparecen las propuestas retiradas y las colecciones antiguas sin perder el borrador', () => {
  const { rerender } = render(<ThesisSocialPanel ticker="NVDA" state={liveState} />);
  const input = screen.getByLabelText('ui.thesisSocial.proposalTitle');
  fireEvent.change(input, { target: { value: 'Mi borrador' } });
  expect(screen.getByTestId('thesis-proposal-accept-5')).toBeVisible();
  rerender(<ThesisSocialPanel ticker="NVDA" state={state} />);
  expect(screen.queryByText('Propuesta privada.')).toBeNull();
  expect(screen.queryByTestId('thesis-proposal-accept-5')).toBeNull();
  expect(screen.queryByTestId('thesis-social-collection-8')).toBeNull();
  expect(screen.getByTestId('thesis-social-subscribe')).toHaveAttribute('aria-pressed', 'false');
  expect(screen.getByTestId('thesis-social-fork')).toBeEnabled();
  expect(screen.getByLabelText('ui.thesisSocial.proposalTitle')).toHaveValue('Mi borrador');
});

it('la primera lectura correcta tras un error recupera también las propuestas y la suscripción', () => {
  const { rerender } = render(<ThesisSocialPanel ticker="NVDA" state={null} />);
  rerender(<ThesisSocialPanel ticker="NVDA" state={liveState} />);
  expect(screen.getByTestId('thesis-proposal-accept-5')).toBeVisible();
  expect(screen.getByTestId('thesis-social-collection-8')).toHaveAttribute('aria-pressed', 'true');
  expect(screen.getByTestId('thesis-social-subscribe')).toHaveAttribute('aria-pressed', 'true');
  expect(screen.getByTestId('thesis-social-fork')).toBeDisabled();
});

it.each([['MSFT', 1], ['NVDA', 2]] as const)('no arrastra contenido ni visibilidad pública a %s / %i', (ticker, id) => {
  const { rerender } = render(<ThesisSocialPanel ticker="NVDA" state={liveState} />);
  fireEvent.change(screen.getByLabelText('ui.thesisSocial.proposalTitle'), { target: { value: 'Privado' } });
  fireEvent.change(screen.getByLabelText('ui.thesisSocial.collectionName'), { target: { value: 'Nueva' } });
  fireEvent.click(screen.getByRole('checkbox'));
  rerender(<ThesisSocialPanel ticker={ticker} state={{ ...state, ticker, thesis_version_id: id }} />);
  expect(screen.getByLabelText('ui.thesisSocial.proposalTitle')).toHaveValue('');
  expect(screen.getByLabelText('ui.thesisSocial.collectionName')).toHaveValue('');
  expect(screen.getByRole('checkbox')).not.toBeChecked();
  expect(screen.queryByText('Propuesta privada.')).toBeNull();
});

it('un resultado tardío no sustituye los datos leídos después', async () => {
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  api.subscribeThesisUpdates.mockImplementationOnce(async () => {
    await pending;
    return { ok: true, data: { subscribed: true } };
  });
  const { rerender } = render(<ThesisSocialPanel ticker="NVDA" state={state} />);
  fireEvent.click(screen.getByTestId('thesis-social-subscribe'));
  rerender(<ThesisSocialPanel ticker="NVDA" state={{ ...state }} />);
  await act(async () => { finish(); await pending; });
  expect(screen.getByTestId('thesis-social-subscribe')).toHaveAttribute('aria-pressed', 'false');
  expect(api.subscribeThesisUpdates).toHaveBeenCalledTimes(1);
});

it('no añade una tesis a una colección después de cambiar de edición durante el alta', async () => {
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  api.createThesisCollection.mockImplementationOnce(async () => {
    await pending;
    return { ok: true, data: overview.collections[0] };
  });
  const { rerender } = render(<ThesisSocialPanel ticker="NVDA" state={state} />);
  fireEvent.change(screen.getByLabelText('ui.thesisSocial.collectionName'), { target: { value: 'Nueva' } });
  fireEvent.click(screen.getByTestId('thesis-social-create-collection'));
  rerender(<ThesisSocialPanel ticker="NVDA" state={{ ...state, thesis_version_id: 8 }} />);
  await act(async () => { finish(); await pending; });
  expect(api.createThesisCollection).toHaveBeenCalledTimes(1);
  expect(api.addThesisToCollection).not.toHaveBeenCalled();
  expect(screen.queryByTestId('thesis-social-collection-8')).toBeNull();
});
