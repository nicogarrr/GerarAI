import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LocaleProvider } from '@/lib/i18n/client';
import { ThesisCommunityCard } from '@/components/research/ThesisCommunityCard';
import type { ThesisCommentsOut, ThesisVotesSummary } from '@/lib/actions/thesis-community.actions';

const actions = vi.hoisted(() => ({
  castThesisVote: vi.fn(),
  removeThesisVote: vi.fn(),
  createThesisComment: vi.fn(),
  editThesisComment: vi.fn(),
  deleteThesisComment: vi.fn(),
  reportThesisComment: vi.fn(),
  followCommentAuthor: vi.fn(),
  unfollowCommentAuthor: vi.fn(),
}));

vi.mock('@/lib/actions/thesis-community.actions', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/lib/actions/thesis-community.actions')>();
  return { ...original, ...actions };
});

const usernameActions = vi.hoisted(() => ({ updateUsername: vi.fn() }));
vi.mock('@/lib/actions/username.actions', () => usernameActions);

const votes: ThesisVotesSummary = {
  thesis_version_id: 10, version: 1, vote_count: 4, holder_vote_count: 3,
  my_vote: false, few_votes: true, label: 'Utilidad percibida',
};

const comments: ThesisCommentsOut = {
  thesis_version_id: 10, version: 1, label: 'Opinion',
  comments: [
    { id: 1, author: 'Inversor #ab12', body: 'Tesis razonable.', created_at: '2026-12-01T10:00:00', edited: false, mine: false, status: 'visible', label: 'Opinion' },
    { id: 2, author: 'Inversor #cd34', body: 'Mi comentario.', created_at: '2026-12-01T11:00:00', edited: true, mine: true, status: 'visible', label: 'Opinion' },
  ],
};

function renderCard(
  props: { votes?: ThesisVotesSummary | null; comments?: ThesisCommentsOut | null } = {},
  locale: 'es' | 'en' = 'es',
) {
  return render(
    <LocaleProvider locale={locale}>
      <ThesisCommunityCard
        ticker="PLTR"
        votes={props.votes === undefined ? votes : props.votes}
        comments={props.comments === undefined ? comments : props.comments}
      />
    </LocaleProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('Comunidad de la tesis', () => {
  it('sin datos (backend caído o sin tesis) no pinta nada', () => {
    const { container } = renderCard({ votes: null, comments: null });
    expect(container.textContent).toBe('');
  });

  it('votos: contador con titulares y aviso de pocos votos', () => {
    renderCard();
    expect(screen.getByTestId('thesis-vote-count').textContent).toBe('4 votos, 3 de titulares');
    expect(screen.getByTestId('thesis-vote-few').textContent).toContain('Pocos votos');
    expect(screen.getByTestId('thesis-vote-toggle').textContent).toContain('Me resulta útil');
  });

  it('votar llama a la acción y actualiza el contador', async () => {
    actions.castThesisVote.mockResolvedValue({ ok: true, data: { ...votes, vote_count: 5, holder_vote_count: 4, my_vote: true } });
    renderCard();
    fireEvent.click(screen.getByTestId('thesis-vote-toggle'));
    await waitFor(() => expect(screen.getByTestId('thesis-vote-count').textContent).toBe('5 votos, 4 de titulares'));
    expect(actions.castThesisVote).toHaveBeenCalledWith('PLTR');
    expect(screen.getByTestId('thesis-vote-toggle').textContent).toContain('Te resulta útil');
  });

  it('quitar el voto llama a DELETE', async () => {
    actions.removeThesisVote.mockResolvedValue({ ok: true, data: { ...votes, vote_count: 3, my_vote: false } });
    renderCard({ votes: { ...votes, my_vote: true } });
    fireEvent.click(screen.getByTestId('thesis-vote-toggle'));
    await waitFor(() => expect(actions.removeThesisVote).toHaveBeenCalledWith('PLTR'));
    await waitFor(() => expect(screen.getByTestId('thesis-vote-count').textContent).toBe('3 votos, 3 de titulares'));
  });

  it('401 al votar pide iniciar sesión', async () => {
    actions.castThesisVote.mockResolvedValue({ ok: false, status: 401, message: 'Inicia sesion para votar' });
    renderCard();
    fireEvent.click(screen.getByTestId('thesis-vote-toggle'));
    await waitFor(() => expect(screen.getByTestId('thesis-community-error').textContent).toBe('Inicia sesión para participar.'));
  });

  it('comentarios: seudónimo, fecha y marca de editado; nunca nombre real', () => {
    renderCard();
    const first = screen.getByTestId('thesis-comment-1');
    expect(first.textContent).toContain('Inversor #ab12');
    expect(first.textContent).toContain('01/12/2026');
    expect(first.textContent).toContain('Tesis razonable.');
    const own = screen.getByTestId('thesis-comment-2');
    expect(own.textContent).toContain('editado');
    expect(screen.getByTestId('thesis-comment-list').textContent).not.toMatch(/Nico|Garcia/);
  });

  it('publicar: añade el comentario y limpia el formulario', async () => {
    actions.createThesisComment.mockResolvedValue({
      ok: true,
      data: { id: 9, author: 'Inversor #ef56', body: 'Nueva idea.', created_at: '2026-12-02T09:00:00', edited: false, mine: true, status: 'visible', label: 'Opinion' },
    });
    renderCard({ comments: { ...comments, comments: [] } });
    expect(screen.getByTestId('thesis-comments-empty')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Nueva idea.' } });
    expect(screen.getByTestId('thesis-comment-counter').textContent).toBe('11/280');
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));
    await waitFor(() => expect(screen.getByTestId('thesis-comment-9').textContent).toContain('Nueva idea.'));
    expect(actions.createThesisComment).toHaveBeenCalledWith('PLTR', 'Nueva idea.');
  });

  it('403 al publicar muestra la regla de titulares del backend', async () => {
    actions.createThesisComment.mockResolvedValue({ ok: false, status: 403, message: 'Solo comentan quienes tienen posicion en esta empresa.' });
    renderCard({ comments: { ...comments, comments: [] } });
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Hola' } });
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));
    await waitFor(() => expect(screen.getByTestId('thesis-community-error').textContent).toContain('Solo comentan'));
  });

  it('sin username: abre el flujo guiado, guarda el nombre y publica el borrador', async () => {
    actions.createThesisComment
      .mockResolvedValueOnce({ ok: false, status: null, code: 'USERNAME_REQUIRED', message: 'Elige un nombre de usuario para comentar.' })
      .mockResolvedValueOnce({
        ok: true,
        data: { id: 9, author: 'inversor_1', body: 'Nueva idea.', created_at: '2026-12-02T09:00:00', edited: false, mine: true, status: 'visible', label: 'Opinion' },
      });
    usernameActions.updateUsername.mockResolvedValue({ ok: true, username: 'inversor_1' });
    renderCard({ comments: { ...comments, comments: [] } });
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Nueva idea.' } });
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));

    // No es un error: se abre el formulario guiado con el aviso de privacidad.
    await waitFor(() => expect(screen.getByTestId('thesis-username-form')).toBeInTheDocument());
    expect(screen.queryByTestId('thesis-community-error')).not.toBeInTheDocument();
    expect(screen.getByTestId('thesis-username-hint').textContent).toContain('sin usar tu nombre real');

    fireEvent.change(screen.getByTestId('thesis-username-input'), { target: { value: 'Inversor_1' } });
    fireEvent.click(screen.getByTestId('thesis-username-save'));
    await waitFor(() => expect(screen.getByTestId('thesis-comment-9').textContent).toContain('Nueva idea.'));
    expect(usernameActions.updateUsername).toHaveBeenCalledWith('Inversor_1');
    expect(actions.createThesisComment).toHaveBeenLastCalledWith('PLTR', 'Nueva idea.');
    expect(screen.queryByTestId('thesis-username-form')).not.toBeInTheDocument();
  });

  it('flujo guiado: nombre en uso muestra el mensaje y no publica', async () => {
    actions.createThesisComment.mockResolvedValue({ ok: false, status: null, code: 'USERNAME_REQUIRED', message: 'Elige un nombre de usuario para comentar.' });
    usernameActions.updateUsername.mockResolvedValue({ ok: false, message: 'Ese nombre de usuario ya está en uso. Prueba con otro.' });
    renderCard({ comments: { ...comments, comments: [] } });
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Nueva idea.' } });
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));
    await waitFor(() => expect(screen.getByTestId('thesis-username-form')).toBeInTheDocument());

    fireEvent.change(screen.getByTestId('thesis-username-input'), { target: { value: 'cogido' } });
    fireEvent.click(screen.getByTestId('thesis-username-save'));
    await waitFor(() => expect(screen.getByTestId('thesis-community-error').textContent).toContain('ya está en uso'));
    // El formulario sigue abierto, el borrador intacto y no se reintenta.
    expect(screen.getByTestId('thesis-username-form')).toBeInTheDocument();
    expect(actions.createThesisComment).toHaveBeenCalledTimes(1);
    expect((screen.getByLabelText(/Tu comentario/) as HTMLTextAreaElement).value).toBe('Nueva idea.');
  });

  it('editar el propio: precarga el texto y guarda', async () => {
    actions.editThesisComment.mockResolvedValue({
      ok: true,
      data: { ...comments.comments[1], body: 'Texto corregido.', edited: true },
    });
    renderCard();
    fireEvent.click(screen.getByTestId('thesis-comment-edit'));
    const box = screen.getByLabelText(/Tu comentario/) as HTMLTextAreaElement;
    expect(box.value).toBe('Mi comentario.');
    fireEvent.change(box, { target: { value: 'Texto corregido.' } });
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));
    await waitFor(() => expect(screen.getByTestId('thesis-comment-2').textContent).toContain('Texto corregido.'));
    expect(actions.editThesisComment).toHaveBeenCalledWith('PLTR', 'Texto corregido.');
  });

  it('borrar pide confirmación y quita el comentario', async () => {
    actions.deleteThesisComment.mockResolvedValue({ ok: true, data: { deleted: true } });
    renderCard();
    fireEvent.click(screen.getByTestId('thesis-comment-delete'));
    fireEvent.click(screen.getByTestId('thesis-comment-delete-yes'));
    await waitFor(() => expect(screen.queryByTestId('thesis-comment-2')).toBeNull());
    expect(actions.deleteThesisComment).toHaveBeenCalledWith('PLTR');
  });

  it('reportar: elige motivo y agradece', async () => {
    actions.reportThesisComment.mockResolvedValue({ ok: true, data: { reported: true } });
    renderCard();
    fireEvent.click(screen.getByTestId('thesis-comment-report-1'));
    fireEvent.click(screen.getByText('Datos falsos'));
    await waitFor(() => expect(screen.getByTestId('thesis-comment-reported-1').textContent).toContain('Reportado'));
    expect(actions.reportThesisComment).toHaveBeenCalledWith(1, 'datos_falsos');
  });

  it('lo oculto de OTRO nunca se muestra aunque el backend lo mande', () => {
    const hiddenOther = { ...comments.comments[0], id: 5, body: 'Texto oculto ajeno.', status: 'hidden' };
    const removedOther = { ...comments.comments[0], id: 6, body: 'Texto retirado ajeno.', status: 'removed' };
    renderCard({ comments: { ...comments, comments: [hiddenOther, removedOther, comments.comments[0]] } });
    expect(screen.queryByText('Texto oculto ajeno.')).toBeNull();
    expect(screen.queryByText('Texto retirado ajeno.')).toBeNull();
    expect(screen.getByTestId('thesis-comment-1')).toBeInTheDocument();
  });

  it('el textarea limita a 280 caracteres', () => {
    renderCard();
    expect(screen.getByLabelText(/Tu comentario/)).toHaveAttribute('maxLength', '280');
  });

  it('el propio comentario oculto por reportes lo dice', () => {
    renderCard({ comments: { ...comments, comments: [{ ...comments.comments[1], status: 'hidden' }] } });
    expect(screen.getByTestId('thesis-comment-hidden').textContent).toContain('Oculto por reportes');
  });

  it('en inglés no queda castellano', () => {
    renderCard({}, 'en');
    expect(screen.getByText('Community')).toBeInTheDocument();
    expect(screen.getByTestId('thesis-vote-count').textContent).toBe('4 votes, 3 from holders');
    expect(document.body.textContent).not.toMatch(/Comunidad|votos|titulares|Publicar/);
  });

  it('los objetivos táctiles reservan 44px en TODOS los botones y estados', () => {
    const { container } = renderCard();
    const assertAll = () => {
      const buttons = Array.from(container.querySelectorAll('button'));
      expect(buttons.length).toBeGreaterThan(0);
      for (const button of buttons) expect(button.className).toMatch(/\bmin-h-11\b/);
    };
    assertAll();
    // Menú de reporte abierto: motivos y cancelar también reservan 44px.
    fireEvent.click(screen.getByTestId('thesis-comment-report-1'));
    assertAll();
    // Edición: sus botones también. La confirmación de borrado sustituye
    // a los botones de editar/borrar, así que se comprueba al final.
    fireEvent.click(screen.getByTestId('thesis-comment-edit'));
    assertAll();
    fireEvent.click(screen.getByTestId('thesis-comment-delete'));
    assertAll();
  });

  describe('seguir a un inversor desde su comentario', () => {
    it('solo en comentarios ajenos visibles, con zona táctil de 44px y estado pulsado', () => {
      renderCard();
      const button = screen.getByTestId('thesis-comment-follow-1');
      expect(button).toHaveAttribute('aria-pressed', 'false');
      expect(button).toHaveAttribute('aria-label', 'Seguir a Inversor #ab12');
      expect(button).toHaveTextContent('Seguir');
      const tokens = (button.getAttribute('class') ?? '').split(/\s+/);
      expect(tokens).toContain('min-h-11');
      expect(tokens).toContain('min-w-11');
      expect(screen.queryByTestId('thesis-comment-follow-2')).toBeNull();
    });

    it('seguir marca Siguiendo sin recargar y dejar de seguir lo revierte', async () => {
      actions.followCommentAuthor.mockResolvedValue({ ok: true, data: { followed: true, author: 'x' } });
      actions.unfollowCommentAuthor.mockResolvedValue({ ok: true, data: { followed: false } });
      renderCard();
      fireEvent.click(screen.getByTestId('thesis-comment-follow-1'));
      await waitFor(() => expect(screen.getByTestId('thesis-comment-follow-1')).toHaveAttribute('aria-pressed', 'true'));
      expect(actions.followCommentAuthor).toHaveBeenCalledWith(1);
      expect(screen.getByTestId('thesis-comment-follow-1')).toHaveTextContent('Siguiendo');
      expect(screen.getByTestId('thesis-comment-follow-1')).toHaveAttribute('aria-label', 'Dejar de seguir a Inversor #ab12');
      fireEvent.click(screen.getByTestId('thesis-comment-follow-1'));
      await waitFor(() => expect(screen.getByTestId('thesis-comment-follow-1')).toHaveAttribute('aria-pressed', 'false'));
      expect(actions.unfollowCommentAuthor).toHaveBeenCalledWith(1);
    });

    it('un comentario que ya viene seguido arranca en Siguiendo', () => {
      const followed: ThesisCommentsOut = { ...comments, comments: [{ ...comments.comments[0], followed: true }, comments.comments[1]] };
      renderCard({ comments: followed });
      expect(screen.getByTestId('thesis-comment-follow-1')).toHaveAttribute('aria-pressed', 'true');
    });

    it.each([
      [422, 'Ese autor no tiene nombre publico: no se puede seguir.'],
      [429, 'Demasiados follows nuevos hoy.'],
    ])('el %i enseña el motivo del backend y no cambia el estado', async (status, message) => {
      actions.followCommentAuthor.mockResolvedValue({ ok: false, status, message });
      renderCard();
      fireEvent.click(screen.getByTestId('thesis-comment-follow-1'));
      await waitFor(() => expect(screen.getByTestId('thesis-community-error')).toHaveTextContent(message));
      expect(screen.getByTestId('thesis-comment-follow-1')).toHaveAttribute('aria-pressed', 'false');
    });

    it('404 avisa de que el comentario ya no está disponible (texto propio, no el del motor)', async () => {
      actions.followCommentAuthor.mockResolvedValue({ ok: false, status: 404, message: 'Comentario no encontrado.' });
      renderCard();
      fireEvent.click(screen.getByTestId('thesis-comment-follow-1'));
      await waitFor(() => expect(screen.getByTestId('thesis-community-error')).toHaveTextContent('Ese comentario ya no está disponible.'));
    });

    it('sin sesión (401) pide iniciar sesión', async () => {
      actions.followCommentAuthor.mockResolvedValue({ ok: false, status: 401, message: 'x' });
      renderCard();
      fireEvent.click(screen.getByTestId('thesis-comment-follow-1'));
      await waitFor(() => expect(screen.getByTestId('thesis-community-error')).toHaveTextContent('Inicia sesión para participar.'));
    });

    it('en inglés usa las etiquetas en inglés', () => {
      renderCard({}, 'en');
      expect(screen.getByTestId('thesis-comment-follow-1')).toHaveTextContent('Follow');
      expect(screen.getByTestId('thesis-comment-follow-1')).toHaveAttribute('aria-label', 'Follow Inversor #ab12');
    });
  });
});

describe('Recuperación sin repetir escrituras', () => {
  it('tras un rechazo conserva el borrador y permite un reintento explícito', async () => {
    actions.createThesisComment
      .mockRejectedValueOnce(new Error('detalle interno'))
      .mockResolvedValueOnce({ ok: true, data: { ...comments.comments[1], body: 'Mi análisis' } });
    renderCard({ comments: { ...comments, comments: [] } });
    const body = screen.getByLabelText(/Tu comentario/);
    const send = screen.getByTestId('thesis-comment-publish');
    fireEvent.change(body, { target: { value: 'Mi análisis' } });
    fireEvent.click(send);
    expect(await screen.findByRole('alert')).not.toHaveTextContent('detalle interno');
    expect(send).toBeEnabled();
    expect(body).toHaveValue('Mi análisis');
    expect(actions.createThesisComment).toHaveBeenCalledTimes(1);
    fireEvent.click(send);
    expect(await screen.findByText('Mi análisis', { selector: 'p' })).toBeVisible();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(body).toHaveValue('');
  });

  it('no vuelve a cambiar el alias si el segundo paso de publicación falla', async () => {
    actions.createThesisComment
      .mockResolvedValueOnce({ ok: false, code: 'USERNAME_REQUIRED' })
      .mockRejectedValueOnce(new Error('offline'));
    usernameActions.updateUsername.mockResolvedValueOnce({ ok: true, username: 'inversor_1' });
    renderCard({ comments: { ...comments, comments: [] } });
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Comentario pendiente' } });
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));
    fireEvent.change(await screen.findByTestId('thesis-username-input'), { target: { value: 'Inversor_1' } });
    fireEvent.click(screen.getByTestId('thesis-username-save'));
    expect(await screen.findByRole('alert')).toBeVisible();
    expect(screen.getByTestId('thesis-comment-publish')).toBeEnabled();
    expect(screen.queryByTestId('thesis-username-form')).toBeNull();
    expect(screen.getByLabelText(/Tu comentario/)).toHaveValue('Comentario pendiente');
    expect(usernameActions.updateUsername).toHaveBeenCalledTimes(1);
    expect(actions.createThesisComment).toHaveBeenCalledTimes(2);
  });

  it('al editar el comentario propio conserva los me gusta sin permitir votar por uno mismo', async () => {
    const mine = { ...comments.comments[1], like_count: 7 };
    actions.editThesisComment.mockResolvedValueOnce({
      ok: true, data: { ...mine, body: 'Actualizado', like_count: 0, my_like: false },
    });
    renderCard({ comments: { ...comments, comments: [mine] } });
    fireEvent.click(screen.getByTestId('thesis-comment-edit'));
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Actualizado' } });
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));
    await waitFor(() => expect(screen.getByTestId('thesis-comment-2')).toHaveTextContent('Actualizado'));
    expect(screen.getByTestId('thesis-comment-own-likes')).toHaveTextContent('7');
    expect(screen.queryByTestId('thesis-comment-like-2')).toBeNull();
  });

  it.each([
    { count: 9, expected: 9 },
    { count: 3, expected: 3 },
    { count: 0, expected: 0 },
    { count: -1, expected: 7 },
    { count: undefined, expected: 7 },
  ])('al editar acepta solo recuentos confirmados del motor: $count → $expected', async ({ count, expected }) => {
    const mine = { ...comments.comments[1], like_count: 7 };
    actions.editThesisComment.mockResolvedValueOnce({
      ok: true, data: { ...mine, body: 'Actualizado', like_count: count, like_count_verified: true },
    });
    renderCard({ comments: { ...comments, comments: [mine] } });
    fireEvent.click(screen.getByTestId('thesis-comment-edit'));
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Actualizado' } });
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));
    await waitFor(() => expect(screen.getByTestId('thesis-comment-2')).toHaveTextContent('Actualizado'));
    if (expected) expect(screen.getByTestId('thesis-comment-own-likes')).toHaveTextContent(String(expected));
    else expect(screen.queryByTestId('thesis-comment-own-likes')).toBeNull();
    expect(screen.queryByTestId('thesis-comment-like-2')).toBeNull();
  });
});

describe('Lectura actualizada de la misma página de tesis', () => {
  const view = (ticker: string, posts: ThesisCommentsOut, snapshot: ThesisVotesSummary | null = votes) => (
    <LocaleProvider locale="es">
      <ThesisCommunityCard ticker={ticker} votes={snapshot} comments={posts} />
    </LocaleProvider>
  );

  it('retira lo moderado, mantiene el borrador de la misma edición y no deja votos antiguos', () => {
    const { rerender } = render(view('PLTR', comments));
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Aún no publicado' } });
    rerender(view('PLTR', { ...comments, comments: [
      { ...comments.comments[0], status: 'hidden' },
      { ...comments.comments[1], body: 'Mi edición en otro navegador.' },
    ] }, null));
    expect(screen.queryByText('Tesis razonable.')).toBeNull();
    expect(screen.getByText('Mi edición en otro navegador.')).toBeVisible();
    expect(screen.queryByTestId('thesis-votes')).toBeNull();
    expect(screen.getByLabelText(/Tu comentario/)).toHaveValue('Aún no publicado');
    expect(actions.createThesisComment).not.toHaveBeenCalled();
  });

  it('se recupera sin desmontar al pasar de no disponible a datos completos', () => {
    const { rerender } = renderCard({ comments: null, votes: null });
    rerender(view('PLTR', comments));
    expect(screen.getByText('Tesis razonable.')).toBeVisible();
    expect(screen.getByTestId('thesis-vote-count')).toHaveTextContent('4 votos');
  });

  it.each([['NVDA', 10], ['PLTR', 11]] as const)('no arrastra una edición a %s / %i', (ticker, id) => {
    const { rerender } = render(view('PLTR', comments));
    fireEvent.click(screen.getByTestId('thesis-comment-edit'));
    expect(screen.getByLabelText(/Tu comentario/)).toHaveValue('Mi comentario.');
    rerender(view(ticker, { ...comments, thesis_version_id: id }, { ...votes, thesis_version_id: id }));
    expect(screen.getByLabelText(/Tu comentario/)).toHaveValue('');
    expect(actions.editThesisComment).not.toHaveBeenCalled();
  });

  it('no transfiere el permiso de borrar al comentario que sustituye al anterior', () => {
    const { rerender } = render(view('PLTR', comments));
    fireEvent.click(screen.getByTestId('thesis-comment-delete'));
    expect(screen.getByTestId('thesis-comment-delete-yes')).toBeVisible();
    rerender(view('PLTR', { ...comments, comments: [{ ...comments.comments[1], id: 21, body: 'Texto nuevo' }] }));
    expect(screen.queryByTestId('thesis-comment-delete-yes')).toBeNull();
    expect(screen.getByText('Texto nuevo')).toBeVisible();
    expect(actions.deleteThesisComment).not.toHaveBeenCalled();
  });

  it('una respuesta de voto tardía no tapa una lectura posterior de la misma versión', async () => {
    let finish!: () => void;
    const pending = new Promise<void>((resolve) => { finish = resolve; });
    actions.castThesisVote.mockImplementationOnce(async () => {
      await pending;
      return { ok: true, data: { ...votes, vote_count: 5, my_vote: true } };
    });
    const { rerender } = render(view('PLTR', comments));
    fireEvent.click(screen.getByTestId('thesis-vote-toggle'));
    rerender(view('PLTR', comments, { ...votes, vote_count: 12, my_vote: true }));
    await act(async () => { finish(); await pending; });
    expect(screen.getByTestId('thesis-vote-count')).toHaveTextContent('12 votos');
    expect(actions.castThesisVote).toHaveBeenCalledTimes(1);
  });

  it('si cambia la tesis al elegir alias, no publica el borrador en segundo plano', async () => {
    let finish!: () => void;
    const pending = new Promise<void>((resolve) => { finish = resolve; });
    actions.createThesisComment.mockResolvedValueOnce({ ok: false, code: 'USERNAME_REQUIRED' });
    usernameActions.updateUsername.mockImplementationOnce(async () => {
      await pending;
      return { ok: true, username: 'inversor_1' };
    });
    const { rerender } = render(view('PLTR', { ...comments, comments: [] }));
    fireEvent.change(screen.getByLabelText(/Tu comentario/), { target: { value: 'Mi opinión de PLTR' } });
    fireEvent.click(screen.getByTestId('thesis-comment-publish'));
    fireEvent.change(await screen.findByTestId('thesis-username-input'), { target: { value: 'inversor_1' } });
    fireEvent.click(screen.getByTestId('thesis-username-save'));
    rerender(view('NVDA', { ...comments, comments: [] }));
    await act(async () => { finish(); await pending; });
    expect(actions.createThesisComment).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText(/Tu comentario/)).toHaveValue('');
    expect(screen.queryByTestId('thesis-username-form')).toBeNull();
  });
});

it('sin alias público solo permite dejar de seguir una cuenta ya seguida', async () => {
  const author = { ...comments.comments[0], followed: true, can_follow: false };
  actions.unfollowCommentAuthor.mockResolvedValueOnce({ ok: true, data: { followed: false } });
  renderCard({ comments: { ...comments, comments: [author] } });
  fireEvent.click(screen.getByTestId('thesis-comment-follow-1'));
  await waitFor(() => expect(screen.queryByTestId('thesis-comment-follow-1')).toBeNull());
  expect(actions.unfollowCommentAuthor).toHaveBeenCalledWith(1);
  expect(actions.followCommentAuthor).not.toHaveBeenCalled();
  expect(screen.getByTestId('thesis-comment-like-1')).toBeVisible();
  expect(screen.getByText(author.body)).toBeVisible();
});
