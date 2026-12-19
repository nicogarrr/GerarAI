import type { ReactNode } from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import { CommunityTheses } from '@/components/research/CommunityTheses';
import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';

const { feed, detail, comments, report, notifications, translation } = vi.hoisted(() => ({
  feed: vi.fn(), detail: vi.fn(), comments: vi.fn(), report: vi.fn(), notifications: vi.fn(),
  translation: { locale: undefined as 'es' | 'en' | undefined },
}));

vi.mock('@/lib/actions/community-comment-review.actions', () => ({ reportUploadedComment: report }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/components/forms/FileUploadInputLazy', () => ({ FileUploadInputLazy: () => null }));
vi.mock('@/components/forms/MutationForm', () => ({
  MutationForm: ({ children }: { children: ReactNode }) => <form>{children}</form>,
}));
vi.mock('@/lib/i18n/server', () => ({
  getT: async () => translation.locale ? createTranslator(translation.locale) : (key: string) => key,
  getFormat: async () => createFormatters('es'),
}));
vi.mock('@/lib/actions/community-theses.actions', () => ({
  getCommunityTheses: feed,
  getCommunityThesisDetail: detail,
  getCommunityThesisComments: comments,
  getCommunityNotifications: notifications,
  uploadCommunityThesis: vi.fn(),
  toggleCommunityThesisLike: vi.fn(),
  forkCommunityThesis: vi.fn(),
  adoptCommunityThesis: vi.fn(),
  checkCommunityThesisCorrections: vi.fn(),
  commentCommunityThesis: vi.fn(),
}));

const thesis = {
  id: 8, version: 3, title: 'Tesis elegida', visibility: 'public', mine: false,
  author: 'ana_inversora', can_read_full: true, ticker: 'NVDA',
};
const full = { ...thesis, corrections: [], chunks: [{ chunk_index: 0, content: 'Texto de la tesis' }] };

beforeEach(() => {
  vi.clearAllMocks();
  translation.locale = undefined;
  feed.mockResolvedValue({ items: [], total: 0, offset: 0, hasMore: false, nextOffset: null });
  notifications.mockResolvedValue(null);
  detail.mockResolvedValue(full);
  comments.mockResolvedValue({ items: [{ id: 7, author: 'lector', body: 'Mi comentario' }], total: 1, offset: 0, hasMore: false, nextOffset: null });
});

it('enlaza a cada tarjeta sin perder la consulta ni pedir comentarios del listado', async () => {
  feed.mockResolvedValue({ items: [thesis, { ...thesis, id: 9 }], total: 2, offset: 0, hasMore: false, nextOffset: null });
  render(await CommunityTheses({ query: 'A & B' }));
  expect(screen.getAllByRole('link', { name: 'research.fichaReadFullThesis' })[1])
    .toHaveAttribute('href', '/comunidad?tesis=A%20%26%20B&leer=9#community-thesis-9');
  expect(document.getElementById('community-thesis-9')).toHaveAttribute('tabindex', '-1');
  expect(comments).not.toHaveBeenCalled();
  expect(detail).not.toHaveBeenCalled();
});

it.each([{ result: { items: [], total: 0, offset: 0, hasMore: false, nextOffset: null } }, { result: null }])('conserva lectura y conversación fuera de la lista ($result)', async ({ result }) => {
  feed.mockResolvedValue(result);
  render(await CommunityTheses({ query: 'otro', selectedId: 8 }));
  expect(screen.getByRole('status')).toHaveTextContent(
    result === null ? 'research.communityTheses.unavailable' : 'common.states.noResults',
  );
  expect(screen.queryByTestId('community-theses-empty')).toBeNull();
  const card = within(document.getElementById('community-thesis-8')!);
  expect(card.getByText('Texto de la tesis')).toBeInTheDocument();
  expect(card.getByText('Mi comentario')).toBeInTheDocument();
  expect(card.getByRole('textbox', { name: 'research.communityTheses.comments' }))
    .toHaveAttribute('id', 'community-comment-8');
  expect(comments).toHaveBeenCalledTimes(1);
  expect(comments).toHaveBeenCalledWith(8, 0);
});

it('la fila de detalle sustituye la del listado y no revela texto de pago', async () => {
  feed.mockResolvedValue({ items: [thesis], total: 1, offset: 0, hasMore: false, nextOffset: null });
  detail.mockResolvedValue({ ...full, can_read_full: false, visibility: 'paid', price_cents: 1930, currency: 'EUR' });
  render(await CommunityTheses({ selectedId: 8 }));
  expect(screen.getAllByText('Tesis elegida')).toHaveLength(1);
  expect(screen.getByText(/19,30/)).toBeInTheDocument();
  expect(screen.queryByText('Texto de la tesis')).toBeNull();
  expect(screen.queryByText('research.fichaReadFullThesis')).toBeNull();
  // Sin botón de compra que no compra ni aviso en línea: el precio va
  // en la meta y el porqué de no poder leerla, en la (i).
  expect(screen.queryByText('research.communityTheses.checkout')).toBeNull();
  expect(screen.queryByText('research.communityTheses.paidPrepared')).toBeNull();
});

it('conserva la cita, con fechas e importes localizados, si fallan los comentarios', async () => {
  const citation = { news_date: '2026-03-04', updated_at: '2026-05-01', claimed_per: 23.8, actual_per: 21.3 };
  detail.mockResolvedValue({ ...full, corrections: [{ id: 1, correction: 'Datos revisados', citation }] });
  comments.mockResolvedValue(null);
  render(await CommunityTheses({ selectedId: 8 }));
  const correction = screen.getByText('Datos revisados').closest('li')!;
  expect(correction).toHaveTextContent('PER 23,8 → 21,3');
  expect(correction).toHaveTextContent(createFormatters('es').formatMarketDate(citation.news_date));
  expect(correction).toHaveTextContent(createFormatters('es').formatUserDate(citation.updated_at));
  expect(screen.getByRole('status')).toHaveTextContent('ui.sectionError.generic');
  expect(screen.queryByTestId('community-theses-empty')).toBeNull();
});

it('no mezcla la conversación con otra tesis si el detalle no corresponde', async () => {
  detail.mockResolvedValue({ ...full, id: 9 });
  render(await CommunityTheses({ selectedId: 8 }));
  expect(screen.getByRole('status')).toHaveTextContent('ui.sectionError.generic');
  expect(screen.queryByText('Texto de la tesis')).toBeNull();
  expect(screen.queryByText('Mi comentario')).toBeNull();
  expect(screen.queryByTestId('community-theses-empty')).toBeNull();
});

it('solo sugiere subir la primera en una lista vacía sin consulta ni lectura', async () => {
  render(await CommunityTheses({ query: '  ' }));
  expect(screen.getByTestId('community-theses-empty')).toBeInTheDocument();
});

it('CT-12: reporta en la tesis elegida, sin confundir su id con el del comentario propio', async () => {
  comments.mockResolvedValue({
    items: [
      { id: 7, mine: false, author: 'lector', body: 'Opinión ajena' },
      { id: 11, mine: true, author: 'yo', body: 'Propio' },
    ],
    total: 2, offset: 0, hasMore: false, nextOffset: null,
  });
  report.mockResolvedValue({ ok: true, data: { reported: true } });
  render(await CommunityTheses({ query: 'otra', selectedId: 8 }));
  // Las notificaciones entran en su propio Suspense (#10572): render()
  // deja su promesa pendiente y el clic puede llegar antes de que React
  // vacíe ese boundary, con el combobox aún sin pintar. Se vacían las
  // microtareas pendientes y se espera al combobox con findBy, sin
  // sleeps: la misma espera que ya usan los avisos de actividad.
  await act(async () => {});
  expect(screen.getAllByRole('button', { name: /Reportar/ })).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: /Reportar comentario de @lector/ }));
  fireEvent.change(
    await screen.findByRole('combobox', { name: /por qué lo reportas/i }),
    { target: { value: 'spam' } },
  );
  fireEvent.click(screen.getByRole('button', { name: 'Reportar' }));
  expect(await screen.findByText('Reportado, gracias.')).toBeInTheDocument();
  expect(report).toHaveBeenCalledWith(8, 7, 'spam');
  expect(screen.getByText('Opinión ajena')).toBeInTheDocument();
});

it('cada aviso de actividad enlaza a su tesis y el comentario a la conversación', async () => {
  notifications.mockResolvedValue({
    items: [
      { kind: 'comment', publication_id: 8, publication_title: 'Tesis elegida', actor: 'lector', excerpt: 'Mi comentario', created_at: '2026-03-04T12:00:00Z' },
      { kind: 'like', publication_id: 9, publication_title: 'Otra tesis', actor: 'ana', created_at: '2026-03-04T13:00:00Z' },
      { kind: 'fork', publication_id: 10, publication_title: 'Tercera tesis', actor: 'luz', created_at: '2026-03-04T14:00:00Z' },
    ],
  });
  render(await CommunityTheses({ query: 'A & B' }));
  const links = await screen.findAllByTestId('community-thesis-notification-link');
  expect(links).toHaveLength(3);
  expect(links[0]).toHaveAttribute(
    'href', '/comunidad?tesis=A%20%26%20B&leer=8#community-thesis-comments-8',
  );
  expect(links[1]).toHaveAttribute(
    'href', '/comunidad?tesis=A%20%26%20B&leer=9#community-thesis-9',
  );
  expect(links[2]).toHaveAttribute(
    'href', '/comunidad?tesis=A%20%26%20B&leer=10#community-thesis-10',
  );
});


it.each([
  ['es', 'Nuevo comentario en «Tesis 100»', 'Nuevo «me gusta» en la tesis «Tesis 111»', 'Se ha creado una copia de «Tesis 112»', '@lector ha comentado «Tesis 101»'],
  ['en', 'New comment on “Tesis 100”', 'New like on “Tesis 111”', 'A copy of “Tesis 112” was created', '@lector commented on “Tesis 101”'],
] as const)('avisa sin autor en la lista principal y plegada (%s)', async (locale, comment, like, fork, named) => {
  translation.locale = locale;
  notifications.mockResolvedValue({ items: Array.from({ length: 13 }, (_, i) => ({
    kind: i === 0 || i === 1 ? 'comment' : i === 12 ? 'fork' : 'like',
    publication_id: 100 + i, publication_title: `Tesis ${100 + i}`,
    actor: i === 1 ? 'lector' : i === 12 ? '~parked-fixture' : null,
    excerpt: i === 0 ? 'Extracto' : null, created_at: null,
  })) });
  render(await CommunityTheses({ query: 'A & B' }));
  const links = await screen.findAllByTestId('community-thesis-notification-link');
  expect(links).toHaveLength(13);
  expect(links[0]).toHaveTextContent(comment);
  expect(links[0]).toHaveTextContent('Extracto');
  expect(links[0]).toHaveAttribute('href', '/comunidad?tesis=A%20%26%20B&leer=100#community-thesis-comments-100');
  expect(links[1]).toHaveTextContent(named);
  expect(links[11].closest('details')).not.toBeNull();
  expect(links[11]).toHaveTextContent(like);
  expect(links[12]).toHaveTextContent(fork);
  expect(links[12]).toHaveAttribute('href', '/comunidad?tesis=A%20%26%20B&leer=112#community-thesis-112');
  for (const link of [links[0], links[11], links[12]]) expect(link).not.toHaveTextContent(/@|~parked-fixture/);
});
