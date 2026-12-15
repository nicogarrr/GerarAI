import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ExperienceModeForm from '@/components/settings/ExperienceModeForm';
import { updateExperienceMode } from '@/lib/actions/experience-mode.actions';

const refresh = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));
vi.mock('@/lib/actions/experience-mode.actions', () => ({
    updateExperienceMode: vi.fn(async (mode: string) => ({ ok: true, mode })),
}));

afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.mocked(updateExperienceMode).mockClear();
    refresh.mockClear();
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
});

it('si la cuenta falla pero la cookie guarda, lo dice y permite seguir', async () => {
    vi.mocked(updateExperienceMode).mockResolvedValueOnce({ ok: false, message: 'sin cuenta' });
    render(<ExperienceModeForm initial="avanzado" />);
    fireEvent.click(screen.getByRole('button', { name: /Simple/ }));
    expect(await screen.findByText(/solo en este navegador/)).toBeTruthy();
    expect(document.cookie).toContain('gerarai_experience_mode=principiante');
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
