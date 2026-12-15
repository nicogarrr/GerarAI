import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { BRAIN_CHAT_MODEL_KEY } from '@/lib/brain/chat-model';
import BrainChatModelForm from '@/components/settings/BrainChatModelForm';

vi.mock('next/navigation', () => ({ usePathname: () => '/settings' }));

const show = (serverModel?: string | null, llmAvailable?: boolean) => render(<LocaleProvider locale="es"><BrainChatModelForm serverModel={serverModel} llmAvailable={llmAvailable} /></LocaleProvider>);

beforeEach(() => {
    window.localStorage.clear();
});

describe('Ajustes > IA: la ruta de chat no es un selector de promociones', () => {
    it('no ofrece una promoción caducada al abrir ajustes', () => {
        show();
        expect(screen.getByRole('heading', { name: 'Modelo del chat general' })).toBeVisible();
        expect(screen.queryByRole('combobox')).toBeNull();
        expect(screen.queryByText(/Hy4/)).toBeNull();
        expect(window.localStorage.getItem(BRAIN_CHAT_MODEL_KEY)).toBeNull();
    });

    it('solo retira la preferencia obsoleta al elegir explícitamente la ruta disponible', () => {
        window.localStorage.setItem(BRAIN_CHAT_MODEL_KEY, 'hy4-flash-free');
        show('gemini-3.5-flash-lite');
        expect(screen.getByRole('status')).toHaveTextContent(/promoción de Hy4 Flash terminó/);
        expect(window.localStorage.getItem(BRAIN_CHAT_MODEL_KEY)).toBe('hy4-flash-free');
        fireEvent.click(screen.getByRole('button', { name: /Usar la ruta indicada/ }));
        expect(window.localStorage.getItem(BRAIN_CHAT_MODEL_KEY)).toBeNull();
        expect(screen.queryByText(/Hy4/)).toBeNull();
    });

    it('no retira la preferencia si no se ha confirmado una ruta', () => {
        window.localStorage.setItem(BRAIN_CHAT_MODEL_KEY, 'hy4-flash-free');
        show();
        expect(screen.queryByRole('button')).toBeNull();
        expect(window.localStorage.getItem(BRAIN_CHAT_MODEL_KEY)).toBe('hy4-flash-free');
    });

    it('muestra la ruta comunicada y deja un enlace al formulario cuando existe', () => {
        show('deepseek-v4.1-flash');
        expect(screen.getByText('Ruta del chat: deepseek-v4.1-flash')).toBeVisible();
        expect(screen.getByRole('link', { name: 'Configurar proveedor y modelo' })).toHaveAttribute('href', '#llm');
    });

    it('sin sección de IA: sin enlace a #llm y con el motivo visible', () => {
        show(undefined, false);
        expect(screen.queryByRole('link', { name: 'Configurar proveedor y modelo' })).not.toBeInTheDocument();
        expect(screen.getByText(/no está disponible ahora mismo/)).toBeInTheDocument();
    });
});
