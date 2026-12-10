import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.refresh }) }));

import LanguageForm from '@/components/settings/LanguageForm';

const openAndPick = async (name: string | RegExp) => {
    const combo = screen.getByRole('combobox', { name: 'Idioma de la app' });
    fireEvent.keyDown(combo, { key: 'Enter' });
    const opt = await screen.findByRole('option', { name });
    fireEvent.click(opt);
};

beforeEach(() => {
    vi.clearAllMocks();
    document.cookie = 'gerarai_locale=; path=/; max-age=0';
});

describe('LanguageForm (lote 44)', () => {
    it('pinta el selector con el idioma actual (es por defecto) y las dos opciones en su propio idioma', async () => {
        render(<LanguageForm />);
        const combo = screen.getByRole('combobox', { name: 'Idioma de la app' });
        expect(combo).toHaveTextContent('Español');
        fireEvent.keyDown(combo, { key: 'Enter' });
        expect(await screen.findByRole('option', { name: 'Español' })).toBeTruthy();
        expect(await screen.findByRole('option', { name: 'English' })).toBeTruthy();
    });

    it('cambiar a English escribe la cookie gerarai_locale=en persistente y refresca el servidor', async () => {
        render(<LanguageForm />);
        await openAndPick('English');
        expect(document.cookie).toContain('gerarai_locale=en');
        expect(m.refresh).toHaveBeenCalledTimes(1);
    });

    it('elegir el idioma ya activo no escribe cookie ni refresca', async () => {
        render(<LanguageForm />);
        await openAndPick('Español');
        expect(document.cookie).not.toContain('gerarai_locale=');
        expect(m.refresh).not.toHaveBeenCalled();
    });
});
