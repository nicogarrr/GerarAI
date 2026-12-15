import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { CompanyForum } from '@/components/research/CompanyForum';
import { ThesisModerationQueue } from '@/components/research/ThesisModerationQueue';
import { LocaleProvider } from '@/lib/i18n/client';
import type { ForumFeed, ForumPost } from '@/lib/actions/company-forum.actions';

const forum = vi.hoisted(() => ({
  publishCompanyPost: vi.fn(), getCompanyForum: vi.fn(), reportCompanyPost: vi.fn(),
  deleteCompanyPost: vi.fn(), moderateCompanyPost: vi.fn(), toggleHelpfulCompanyPost: vi.fn(),
}));
const other = vi.hoisted(() => ({ updateUsername: vi.fn(), moderateThesisComment: vi.fn() }));
vi.mock('@/lib/actions/company-forum.actions', () => forum);
vi.mock('@/lib/actions/username.actions', () => other);
vi.mock('@/lib/actions/thesis-community.actions', () => other);

const post: ForumPost = {
  id: 8, author: 'norte', body: '¿Ha cambiado el margen?', replies: 1, hidden: false, mine: false,
  can_report: true, reported: false, created_at: '2026-12-01T10:00:00Z', is_reply: false, reply_to: null,
  helpful: 3, voted: false, author_points: 7, author_level: 'activo',
};
const reply: ForumPost = {
  ...post, id: 9, author: 'sur', body: 'Revisaría el último informe.', mine: true, can_report: false,
  is_reply: true, replies: 0, reply_to: { id: 8, author: 'norte', body: post.body },
};
const feed: ForumFeed = { ticker: 'NVDA', posts: [post], parent: null, next_before: null };
const ok = <T,>(data: T) => ({ ok: true as const, data });
const button = (name: string) => screen.getByRole('button', { name });
const edit = (value: string) => fireEvent.change(screen.getByRole('textbox', { name: /Comentario sobre/ }), { target: { value } });

function renderForum(data: ForumFeed | null = feed, username: string | null = 'sur', locale: 'es' | 'en' = 'es') {
  return render(<LocaleProvider locale={locale}>
    <CompanyForum ticker="NVDA" username={username}
      initial={data ? ok(data) : { ok: false, status: 503, message: 'Sin conexión' }} />
  </LocaleProvider>);
}

beforeEach(() => vi.resetAllMocks());

describe('Foro por empresa', () => {
  it.each([
    ['es', 'Tesis v3', 'Evidencia'],
    ['en', 'Thesis v3', 'Evidence'],
  ] as const)('conserva la edición citada sin enlazarla a la última tesis (%s)', (locale, version, evidence) => {
    const url = 'https://example.org/informe';
    renderForum({ ...feed, posts: [{ ...post, thesis_version: 3, evidence_url: url }] }, 'sur', locale);
    const article = within(screen.getByRole('article'));
    expect(article.getByText(version).closest('a')).toBeNull();
    expect(article.queryByRole('link', { name: version })).toBeNull();
    expect(article.getByRole('link', { name: evidence })).toHaveAttribute('href', url);
  });

  it('sin username deja leer, manda a Ajustes a elegirlo y no publica (sin alias de foro)', async () => {
    renderForum(feed, null);
    expect(screen.getByRole('article').textContent).toContain('@norte');
    expect(screen.getByText(/Aún no tienes nombre de usuario/)).toBeTruthy();
    const link = screen.getByRole('link', { name: 'Elegir mi nombre de usuario' });
    expect(link.getAttribute('href')).toBe('/settings/perfil#username');
    // Sin formulario de alias dentro del foro: solo el cuadro del comentario.
    expect(screen.queryByRole('textbox', { name: 'Nombre de usuario' })).toBeNull();
    edit(reply.body);
    expect(button('Publicar')).toHaveProperty('disabled', true);
    expect(forum.publishCompanyPost).not.toHaveBeenCalled();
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
    await screen.findByText('@norte', { selector: 'header span' });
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
