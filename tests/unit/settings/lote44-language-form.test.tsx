import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ refresh: vi.fn(), saveLanguage: vi.fn(async () => ({ language: 'en', supported: ['es', 'en'], generation_enabled: false })) }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.refresh }) }));
vi.mock('@/lib/actions/language.actions', () => ({ saveLanguagePreference: m.saveLanguage }));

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

    it('cambiar a English escribe la asignacion exacta de cookie persistente y refresca el servidor', async () => {
        // Espia del setter: jsdom no expira cookies, hay que pinear la cadena
        // completa (mata el mutante sin max-age -> cookie de sesion).
        const assigned: string[] = [];
        const proto = Document.prototype;
        const original = Object.getOwnPropertyDescriptor(proto, 'cookie')!;
        Object.defineProperty(proto, 'cookie', {
            configurable: true,
            get: original.get,
            set: function (this: Document, v: string) { assigned.push(v); original.set!.call(this, v); },
        });
        try {
            render(<LanguageForm />);
            await openAndPick('English');
            expect(assigned).toContain('gerarai_locale=en; path=/; max-age=31536000; samesite=lax');
            expect(m.refresh).toHaveBeenCalledTimes(1);
            expect(m.saveLanguage).toHaveBeenCalledWith('en');
        } finally {
            Object.defineProperty(proto, 'cookie', original);
        }
    });

    it('elegir el idioma ya activo no escribe cookie ni refresca', async () => {
        render(<LanguageForm />);
        await openAndPick('Español');
        expect(document.cookie).not.toContain('gerarai_locale=');
        expect(m.refresh).not.toHaveBeenCalled();
        expect(m.saveLanguage).not.toHaveBeenCalled();
    });
});
