import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { CompanyForum } from '@/components/research/CompanyForum';
import { ThesisModerationQueue } from '@/components/research/ThesisModerationQueue';
import { LocaleProvider } from '@/lib/i18n/client';
import type { ForumFeed, ForumPost } from '@/lib/actions/company-forum.actions';

const forum = vi.hoisted(() => ({
  publishCompanyPost: vi.fn(), getCompanyForum: vi.fn(), reportCompanyPost: vi.fn(),
  deleteCompanyPost: vi.fn(), moderateCompanyPost: vi.fn(), toggleHelpfulCompanyPost: vi.fn(),
  followForumAuthor: vi.fn(), unfollowForumAuthor: vi.fn(),
}));
const other = vi.hoisted(() => ({ updateUsername: vi.fn(), checkUsernameAvailability: vi.fn(async () => 'free'), moderateThesisComment: vi.fn() }));
vi.mock('@/lib/actions/company-forum.actions', () => forum);
vi.mock('@/lib/actions/username.actions', () => other);
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/thesis-community.actions', () => other);

const post: ForumPost = {
  id: 8, author: 'norte', body: '¿Ha cambiado el margen?', replies: 1, hidden: false, mine: false,
  can_report: true, reported: false, created_at: '2026-12-01T10:00:00Z', is_reply: false, reply_to: null,
  helpful: 3, voted: false, followed: false, author_points: 7, author_level: 'activo',
};
const reply: ForumPost = {
  ...post, id: 9, author: 'sur', body: 'Revisaría el último informe.', mine: true, can_report: false,
  is_reply: true, replies: 0, reply_to: { id: 8, author: 'norte', body: post.body },
};
const feed: ForumFeed = { ticker: 'NVDA', posts: [post], parent: null, next_before: null };
const ok = <T,>(data: T) => ({ ok: true as const, data });
const button = (name: string) => screen.getByRole('button', { name });
const edit = (value: string) => fireEvent.change(screen.getByRole('textbox', { name: /Comentario sobre/ }), { target: { value } });

function renderForum(data: ForumFeed | null = feed, username: string | null = 'sur', locale: 'es' | 'en' = 'es', selectedId?: number) {
  return render(<LocaleProvider locale={locale}>
    <CompanyForum ticker="NVDA" username={username} selectedId={selectedId}
      initial={data ? ok(data) : { ok: false, status: 503, message: 'Sin conexión' }} />
  </LocaleProvider>);
}

beforeEach(() => vi.resetAllMocks());

describe('Foro por empresa', () => {
  it.each([
    ['es', /Comentario sobre/, 'Sin enlaces en el texto; usa el campo Evidencia para adjuntar un enlace HTTPS.', /Evidencia .*opcional/],
    ['en', /Comment on/, 'No links in the comment text; use the Evidence field to attach an HTTPS link.', /Evidence .*optional/],
  ] as const)('la ayuda del comentario distingue el texto del enlace opcional (%s)', (locale, editor, instructions, evidence) => {
    renderForum(feed, 'sur', locale);
    expect(screen.getByRole('textbox', { name: editor })).toHaveAccessibleDescription(expect.stringContaining(instructions));
    expect(screen.getByRole('textbox', { name: evidence })).toHaveAttribute('type', 'url');
  });

  it.each([
    ['es', 'Tesis de NVDA citada · v3', 'Evidencia'],
    ['en', 'Cited NVDA thesis · v3', 'Evidence'],
  ] as const)('conserva la edición citada sin enlazarla a la última tesis (%s)', (locale, version, evidence) => {
    const url = 'https://example.org/informe';
    renderForum({ ...feed, posts: [{ ...post, thesis_version: 3, evidence_url: url }] }, 'sur', locale);
    const article = within(screen.getByRole('article'));
    expect(article.getByText('@norte')).toBeVisible();
    expect(article.queryByRole('link', { name: '@norte' })).not.toBeInTheDocument();
    expect(article.getByText(version).closest('a')).toBeNull();
    expect(article.queryByRole('link', { name: version })).toBeNull();
    expect(article.getByRole('link', { name: evidence })).toHaveAttribute('href', url);
  });

  it('el comentario enlazado dice en qué foro estás', () => {
    renderForum(feed, 'sur', 'es', post.id);
    expect(screen.getByTestId('forum-selected-context')).toHaveTextContent('Comentario enlazado · Foro de NVDA');
    expect(screen.getByRole('region', { name: 'Comentario enlazado · Foro de NVDA' })).toBeVisible();
  });

  it.each([
    ['es', 'Aún no tienes nombre de usuario. Elígelo aquí para participar.'],
    ['en', 'You don’t have a username yet. Choose one here to join the discussion.'],
  ] as const)('sin username, el aviso indica el mismo formulario visible (%s)', (locale, prompt) => {
    renderForum(feed, null, locale);
    const inline = within(screen.getByTestId('forum-username-inline'));
    expect(inline.getByText(prompt)).toBeVisible();
    expect(inline.getByRole('textbox')).toBeVisible();
    expect(inline.getByTestId('username-save')).toBeVisible();
  });

  it('sin username deja leer, lo elige en el foro y publica sin perder el borrador', async () => {
    other.updateUsername.mockResolvedValue({ ok: true, username: 'recien_llegado' });
    forum.publishCompanyPost.mockResolvedValue(ok({ ...reply, author: 'recien_llegado', reply_to: null, is_reply: false }));
    renderForum(feed, null);
    expect(screen.getByRole('article').textContent).toContain('@norte');
    expect(screen.getByText(/Aún no tienes nombre de usuario/)).toBeTruthy();
    // Mismo username de la cuenta elegido en línea (sin alias de foro y
    // sin mandar a Ajustes perdiendo el borrador ya escrito).
    edit(reply.body);
    expect(button('Publicar')).toHaveProperty('disabled', true);
    fireEvent.change(screen.getByRole('textbox', { name: 'Nombre de usuario' }), { target: { value: 'recien_llegado' } });
    fireEvent.click(screen.getByTestId('username-save'));
    await screen.findByText(/Publicas como @recien_llegado/);
    expect(screen.getByRole('textbox', { name: /Comentario sobre/ })).toHaveProperty('value', reply.body);
    expect(button('Publicar')).toHaveProperty('disabled', false);
    fireEvent.click(button('Publicar'));
    await screen.findByText('Comentario publicado.');
    expect(forum.publishCompanyPost).toHaveBeenCalledWith('NVDA', reply.body, null, 'recien_llegado', { attachThesis: false, evidenceUrl: '' });
  });

  it('con username publica como @username, sin paso de alias', async () => {
    forum.publishCompanyPost.mockResolvedValue(ok({ ...reply, reply_to: null, is_reply: false }));
    renderForum(feed, 'sur');
    expect(screen.getByText(/Publicas como @sur/)).toBeTruthy();
    edit(reply.body);
    fireEvent.click(button('Publicar'));
    await screen.findByText('Comentario publicado.');
    expect(forum.publishCompanyPost).toHaveBeenCalledWith('NVDA', reply.body, null, 'sur', { attachThesis: false, evidenceUrl: '' });
  });

  it('mantiene el destino al actualizar o fallar y no redirige un borrador a otro hilo', async () => {
    forum.getCompanyForum.mockResolvedValue(ok(feed));
    forum.publishCompanyPost.mockResolvedValueOnce({ ok: false, status: 404, message: 'Comentario retirado' })
      .mockResolvedValueOnce(ok(reply));
    renderForum();
    fireEvent.click(button('Responder'));
    expect(document.activeElement).toBe(screen.getByRole('textbox', { name: /Comentario sobre/ }));
    edit(reply.body);
    fireEvent.click(button('Respuestas (1)'));
    expect(screen.getByRole('alert').textContent).toContain('borrador');
    expect(forum.getCompanyForum).not.toHaveBeenCalled();
    fireEvent.click(button('Actualizar'));
    await waitFor(() => expect(button('Publicar respuesta')).toHaveProperty('disabled', false));
    fireEvent.click(button('Publicar respuesta'));
    await screen.findByText('Comentario retirado');
    expect(screen.getByRole('textbox', { name: /Comentario sobre/ })).toHaveProperty('value', reply.body);
    fireEvent.click(button('Publicar respuesta'));
    await screen.findByText('Comentario publicado.');
    expect(forum.publishCompanyPost).toHaveBeenLastCalledWith('NVDA', reply.body, post.id, 'sur', { attachThesis: false, evidenceUrl: '' });
    expect(button('Respuestas (2)')).toBeTruthy();
  });

  it('una página adicional conserva las anteriores y no permite reportar dos veces', async () => {
    forum.getCompanyForum.mockResolvedValueOnce(ok({ ...feed, posts: [post] }));
    forum.reportCompanyPost.mockResolvedValue(ok({ duplicate: true, hidden: false }));
    renderForum({ ...feed, posts: [reply], next_before: 9 });
    fireEvent.click(button('Ver comentarios anteriores'));
    await screen.findByText('@norte');
    expect(forum.getCompanyForum).toHaveBeenCalledWith('NVDA', 9, null);
    expect(screen.getAllByRole('article')).toHaveLength(2);
    fireEvent.click(button('Reportar'));
    fireEvent.click(button('Spam'));
    await screen.findByText('Ya habías reportado este comentario.');
    expect(forum.reportCompanyPost).toHaveBeenCalledWith('NVDA', 8, 'spam');
    expect(screen.queryByRole('button', { name: 'Reportar' })).toBeNull();
    expect(screen.getByText('Reportado')).toBeTruthy();
  });

  it('borrar pide confirmación y limpia también la cita de otra cuenta', async () => {
    forum.deleteCompanyPost.mockResolvedValue(ok({ deleted: true }));
    renderForum({ ...feed, posts: [{ ...reply, mine: false }, { ...post, mine: true }] });
    fireEvent.click(button('Borrar'));
    expect(forum.deleteCompanyPost).not.toHaveBeenCalled();
    fireEvent.click(button('Sí, borrar'));
    await screen.findByText('El comentario original ya no está disponible.');
    expect(forum.deleteCompanyPost).toHaveBeenCalledWith('NVDA', 8);
    expect(screen.queryByText(post.body)).toBeNull();
    expect(screen.getByText(reply.body)).toBeTruthy();
  });

  it('distingue el error inicial del vacío, ofrece carga y reintento sin mensajes ficticios', async () => {
    forum.getCompanyForum.mockResolvedValueOnce(ok({ ...feed, posts: [] }));
    renderForum(null, 'sur', 'en');
    expect(screen.getByRole('alert').textContent).toContain('Sin conexión');
    expect(screen.queryByRole('textbox')).toBeNull();
    fireEvent.click(button('Retry'));
    expect(screen.getByRole('status').textContent).toMatch(/Loading/);
    await screen.findByText(/No comments on NVDA yet/);
    expect(screen.queryByRole('article')).toBeNull();
  });

  it('dos incidencias con el mismo id se moderan en sus circuitos respectivos', async () => {
    const item = { id: 7, company_id: 50, body: 'Comentario', hidden_reason: null, reports: { spam: 1 } };
    forum.moderateCompanyPost.mockResolvedValue(ok({ id: 7, status: 'visible' }));
    other.moderateThesisComment.mockResolvedValue(ok({ id: 7, status: 'removed' }));
    render(<LocaleProvider locale="es">
      <ThesisModerationQueue items={[item]} />
      <ThesisModerationQueue items={[{ ...item, ticker: 'NVDA' }]} forum />
    </LocaleProvider>);
    const queue = within(screen.getByTestId('forum-moderation'));
    fireEvent.click(queue.getByRole('button', { name: 'Mantener visible' }));
    await queue.findByText('No hay reportes pendientes en el foro.');
    expect(forum.moderateCompanyPost).toHaveBeenCalledWith(7, 'restore');
    expect(other.moderateThesisComment).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('thesis-moderation-remove-7'));
    fireEvent.click(screen.getByTestId('thesis-moderation-remove-yes-7'));
    await screen.findByTestId('thesis-moderation-empty');
    expect(other.moderateThesisComment).toHaveBeenCalledWith(7, 'remove');
  });

  it('vota útil, muestra la reputación del autor y refleja el estado del servidor', async () => {
    forum.toggleHelpfulCompanyPost.mockResolvedValue(ok({ helpful: 4, voted: true }));
    renderForum();
    expect(screen.getByText(/7 puntos · Activo/)).toBeTruthy();
    const vote = button('Útil 3');
    expect(vote.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(vote);
    await screen.findByRole('button', { name: 'Útil 4' });
    expect(forum.toggleHelpfulCompanyPost).toHaveBeenCalledWith('NVDA', 8);
    expect(button('Útil 4').getAttribute('aria-pressed')).toBe('true');
  });

  it('la cola del foro muestra contexto del autor y puede retirarlo y pausarlo', async () => {
    forum.moderateCompanyPost.mockResolvedValue(
      ok({ id: 7, status: 'removed', suspended_until: '2026-12-21T00:00:00Z' }));
    render(<LocaleProvider locale="es">
      <ThesisModerationQueue forum items={[{
        id: 7, company_id: 50, ticker: 'NVDA', body: 'Comentario', hidden_reason: null,
        reports: { abuso: 2 }, author: 'norte', author_points: 12,
        author_removed: 2, suspended_until: null,
      }]} />
    </LocaleProvider>);
    expect(screen.getByText(/@norte · 12 puntos · 2 retirados antes/)).toBeTruthy();
    fireEvent.click(screen.getByTestId('forum-moderation-suspend-7'));
    expect(screen.getByText(/no podrá publicar en el foro durante 7 días/)).toBeTruthy();
    fireEvent.click(screen.getByTestId('forum-moderation-suspend-yes-7'));
    await screen.findByText('No hay reportes pendientes en el foro.');
    expect(forum.moderateCompanyPost).toHaveBeenCalledWith(7, 'suspend');
  });
});


describe('Seguir al autor desde el foro', () => {
  it('sigue y deja de seguir sin salir del comentario', async () => {
    forum.followForumAuthor.mockResolvedValue(ok({ followed: true, author: 'norte' }));
    forum.unfollowForumAuthor.mockResolvedValue(ok({ followed: false }));
    renderForum();
    fireEvent.click(button('Seguir a norte'));
    await waitFor(() => expect(button('Dejar de seguir a norte')).toBeTruthy());
    expect(forum.followForumAuthor).toHaveBeenCalledWith('NVDA', post.id);
    fireEvent.click(button('Dejar de seguir a norte'));
    await waitFor(() => expect(button('Seguir a norte')).toBeTruthy());
    expect(forum.unfollowForumAuthor).toHaveBeenCalledWith('NVDA', post.id);
  });

  it('en tu propio comentario no ofrece seguirte', () => {
    renderForum({ ...feed, posts: [{ ...post, mine: true, can_report: false }] });
    expect(screen.queryByRole('button', { name: /Seguir a/ })).toBeNull();
  });
});
