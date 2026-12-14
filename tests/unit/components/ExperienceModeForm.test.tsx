import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ExperienceModeForm from '@/components/settings/ExperienceModeForm';

const refresh = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));

afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    document.cookie = 'gerarai_experience_mode=; path=/; max-age=0';
});

it('avisa cuando el navegador bloquea la preferencia y permite reintentar', () => {
    const blocked = vi.spyOn(Document.prototype, 'cookie', 'set').mockImplementation(() => {});
    render(<ExperienceModeForm initial="avanzado" />);
    const button = screen.getByRole('button', { name: /Principiante/i });
    fireEvent.click(button);
    expect(screen.getByRole('alert')).toHaveTextContent(/cookies/);
    expect(refresh).not.toHaveBeenCalled();
    blocked.mockRestore();
    fireEvent.click(button);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(refresh).toHaveBeenCalledOnce();
});
