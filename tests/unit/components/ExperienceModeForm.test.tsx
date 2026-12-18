import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ExperienceModeForm from '@/components/settings/ExperienceModeForm';
import { ExperienceModeProvider, HeaderExperienceLevel } from '@/components/ui/experience-mode';
import { updateExperienceMode } from '@/lib/actions/experience-mode.actions';

const refresh = vi.fn();
const replace = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh, replace }) }));
vi.mock('@/lib/actions/experience-mode.actions', () => ({
    updateExperienceMode: vi.fn(async (mode: string) => ({ ok: true, mode })),
}));

afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.mocked(updateExperienceMode).mockClear();
    refresh.mockClear();
    replace.mockClear();
    document.cookie = 'gerarai_experience_mode=; path=/; max-age=0';
});

it('ofrece Simple, Intermedio y Experto y guarda la elección en la cuenta y la cookie', async () => {
    render(<ExperienceModeForm initial="avanzado" />);
    expect(screen.getByRole('button', { name: /Experto/ })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: /Intermedio/ }));
    await waitFor(() => expect(updateExperienceMode).toHaveBeenCalledWith('intermedio'));
    expect(document.cookie).toContain('gerarai_experience_mode=intermedio');
    await waitFor(() => expect(screen.getByRole('button', { name: /Intermedio/ })).toHaveAttribute('aria-pressed', 'true'));
    expect(refresh).toHaveBeenCalled();
});

it('en el onboarding no preselecciona ningún nivel y al elegir deja constancia', async () => {
    render(<ExperienceModeForm initial={null} variant="onboarding" />);
    for (const name of [/Simple/, /Intermedio/, /Experto/]) {
        expect(screen.getByRole('button', { name })).toHaveAttribute('aria-pressed', 'false');
    }
    fireEvent.click(screen.getByRole('button', { name: /Simple/ }));
    await waitFor(() => expect(updateExperienceMode).toHaveBeenCalledWith('principiante'));
    expect(await screen.findByText(/Nivel Simple guardado/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Experto/ })).toBeNull();
    // Guardar el nivel no expulsa al panel: la guía se queda (?guia=1)
    // para seguir la ruta corta de tres pasos.
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/inicio?guia=1'));
});

it('al volver a la guía con nivel ya elegido deja constancia sin reofrecer el selector', () => {
    render(<ExperienceModeForm initial="intermedio" variant="onboarding" />);
    expect(screen.getByText(/Nivel Intermedio guardado/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Simple/ })).toBeNull();
    expect(replace).not.toHaveBeenCalled();
});

it('si la cuenta falla pero la cookie guarda, lo dice y permite seguir', async () => {
    vi.mocked(updateExperienceMode).mockResolvedValueOnce({ ok: false, message: 'sin cuenta' });
    render(<ExperienceModeForm initial="avanzado" />);
    fireEvent.click(screen.getByRole('button', { name: /Simple/ }));
    expect(await screen.findByText(/solo en este navegador/)).toBeTruthy();
    expect(document.cookie).toContain('gerarai_experience_mode=principiante');
});

it('con elección válida en la cuenta, un fallo de cuenta no cambia el nivel marcado ni lo da por guardado', async () => {
    // La cookie se escribe, pero es inerte: una elección válida en la cuenta
    // manda siempre al pintar (resolveExperienceMode). Decir «guardado en
    // este navegador» o marcar el nivel nuevo sería mentira: cabecera e
    // Inicio seguirían en el nivel de la cuenta.
    vi.mocked(updateExperienceMode).mockResolvedValueOnce({ ok: false, message: 'sin cuenta' });
    render(<ExperienceModeForm initial="principiante" accountChoice="principiante" />);
    fireEvent.click(screen.getByRole('button', { name: /Intermedio/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/No se pudo guardar/);
    expect(screen.queryByText(/solo en este navegador/)).toBeNull();
    expect(screen.getByRole('button', { name: /Simple/ })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /Intermedio/ })).toHaveAttribute('aria-pressed', 'false');
    expect(refresh).not.toHaveBeenCalled();
});

it('sin elección en la cuenta, el guardado solo en navegador sí aplica y el aviso es cierto', async () => {
    // Caso en el que la cookie SÍ manda: la cuenta no tiene elección válida,
    // así que resolveExperienceMode cae en la cookie de este navegador.
    vi.mocked(updateExperienceMode).mockResolvedValueOnce({ ok: false, message: 'sin cuenta' });
    render(<ExperienceModeForm initial="principiante" accountChoice={null} />);
    fireEvent.click(screen.getByRole('button', { name: /Intermedio/ }));
    expect(await screen.findByText(/solo en este navegador/)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Intermedio/ })).toHaveAttribute('aria-pressed', 'true');
});

it('resincroniza el nivel marcado cuando el servidor confirma otro valor', async () => {
    // El estado local nace de `initial`, pero antes nunca se actualizaba: una
    // respuesta refrescada (p. ej. tras guardar desde otro dispositivo) podía
    // dejar la cabecera en Simple y el selector marcando Intermedio.
    const { rerender } = render(<ExperienceModeForm initial="intermedio" accountChoice="intermedio" />);
    expect(screen.getByRole('button', { name: /Intermedio/ })).toHaveAttribute('aria-pressed', 'true');
    rerender(<ExperienceModeForm initial="principiante" accountChoice="principiante" />);
    await waitFor(() => expect(screen.getByRole('button', { name: /Simple/ })).toHaveAttribute('aria-pressed', 'true'));
    expect(screen.getByRole('button', { name: /Intermedio/ })).toHaveAttribute('aria-pressed', 'false');
});

it('el aviso «solo en este navegador» es cierto mientras la cuenta no confirme otro nivel, y se retira cuando lo hace', async () => {
    // Sin elección en la cuenta la cookie sí manda: el aviso es cierto y
    // debe verse. Si después el servidor confirma otro nivel (guardado en
    // otro dispositivo o reintento posterior), ese aviso queda obsoleto y
    // no puede seguir mostrándose junto al nivel confirmado.
    vi.mocked(updateExperienceMode).mockResolvedValueOnce({ ok: false, message: 'sin cuenta' });
    const { rerender } = render(<ExperienceModeForm initial="principiante" accountChoice={null} />);
    fireEvent.click(screen.getByRole('button', { name: /Intermedio/ }));
    expect(await screen.findByText(/solo en este navegador/)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Intermedio/ })).toHaveAttribute('aria-pressed', 'true');
    // La cuenta confirma después Experto: chip y selector se alinean y el
    // aviso de «solo en este navegador» desaparece.
    rerender(<ExperienceModeForm initial="avanzado" accountChoice="avanzado" />);
    await waitFor(() => expect(screen.getByRole('button', { name: /Experto/ })).toHaveAttribute('aria-pressed', 'true'));
    expect(screen.queryByText(/solo en este navegador/)).toBeNull();
});

it('el aviso «solo en este navegador» se retira cuando la cuenta confirma el MISMO nivel, sin darlo por guardado en cuenta', async () => {
    // Secuencia exacta del caso: guardado local con cuenta sin nivel →
    // refresh con cookie efectiva (aviso verdadero, se conserva) → refresh
    // que confirma ese nivel en la cuenta (aviso obsoleto: se retira, pero
    // sin afirmar que ESTA escritura quedó en la cuenta).
    vi.mocked(updateExperienceMode).mockResolvedValueOnce({ ok: false, message: 'sin cuenta' });
    const { rerender } = render(<ExperienceModeForm initial="principiante" accountChoice={null} />);
    fireEvent.click(screen.getByRole('button', { name: /Intermedio/ }));
    expect(await screen.findByText(/solo en este navegador/)).toBeTruthy();
    rerender(<ExperienceModeForm initial="intermedio" accountChoice={null} />);
    expect(screen.getByText(/solo en este navegador/)).toBeTruthy();
    rerender(<ExperienceModeForm initial="intermedio" accountChoice="intermedio" />);
    await waitFor(() => expect(screen.queryByText(/solo en este navegador/)).toBeNull());
    expect(screen.queryByText(/Nivel guardado en tu cuenta/)).toBeNull();
    expect(screen.getByRole('button', { name: /Intermedio/ })).toHaveAttribute('aria-pressed', 'true');
});

it('la confirmación «guardado en tu cuenta» sobrevive al refresh que confirma el mismo nivel', async () => {
    const { rerender } = render(<ExperienceModeForm initial="principiante" accountChoice="principiante" />);
    fireEvent.click(screen.getByRole('button', { name: /Intermedio/ }));
    expect(await screen.findByText(/Nivel guardado en tu cuenta/)).toBeTruthy();
    // El refresh confirma el MISMO nivel que el aviso: no era obsoleto y se conserva.
    rerender(<ExperienceModeForm initial="intermedio" accountChoice="intermedio" />);
    expect(screen.getByText(/Nivel guardado en tu cuenta/)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Intermedio/ })).toHaveAttribute('aria-pressed', 'true');
});

it('avisa cuando ni la cuenta ni la cookie guardan y permite reintentar', async () => {
    const blocked = vi.spyOn(Document.prototype, 'cookie', 'set').mockImplementation(() => {});
    vi.mocked(updateExperienceMode).mockResolvedValueOnce({ ok: false, message: 'sin cuenta' });
    render(<ExperienceModeForm initial="avanzado" />);
    const button = screen.getByRole('button', { name: /Simple/ });
    fireEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent(/cookies/);
    expect(refresh).not.toHaveBeenCalled();
    blocked.mockRestore();
    fireEvent.click(button);
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    expect(refresh).toHaveBeenCalled();
});

it('la cabecera se sincroniza al guardar el nivel, sin esperar al refresh', async () => {
    render(
        <ExperienceModeProvider mode="avanzado">
            <HeaderExperienceLevel />
            <ExperienceModeForm initial="avanzado" />
        </ExperienceModeProvider>,
    );
    const link = screen.getByRole('link', { name: 'Nivel de detalle: Experto' });
    expect(link).toHaveAttribute('href', '/settings/perfil#nivel');
    expect(link.textContent).toBe('Nivel de detalle Experto');
    fireEvent.click(screen.getByRole('button', { name: /Intermedio/ }));
    await waitFor(() => expect(screen.getByRole('link', { name: 'Nivel de detalle: Intermedio' }).textContent).toBe('Nivel de detalle Intermedio'));
});
