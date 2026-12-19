import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import PrivacyModeForm from '@/components/settings/PrivacyModeForm';
import { PRIVACY_MODE_KEY } from '@/lib/privacy-mode';

beforeEach(() => {
    window.localStorage.clear();
    delete document.documentElement.dataset.privacyMode;
});
afterEach(cleanup);

describe('PrivacyModeForm (Ajustes > Perfil)', () => {
    it('interruptor accesible que oculta y muestra importes y se guarda en el navegador', () => {
        render(<PrivacyModeForm />);
        const toggle = screen.getByRole('switch', { name: /importes visibles/i });
        expect(toggle).toHaveAttribute('aria-checked', 'false');
        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute('aria-checked', 'true');
        expect(document.documentElement.dataset.privacyMode).toBe('on');
        expect(window.localStorage.getItem(PRIVACY_MODE_KEY)).toBe('on');
        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute('aria-checked', 'false');
        expect(document.documentElement.dataset.privacyMode).toBe('off');
    });

    it('al montar refleja el estado guardado', () => {
        window.localStorage.setItem(PRIVACY_MODE_KEY, 'on');
        render(<PrivacyModeForm />);
        expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'true');
        expect(document.documentElement.dataset.privacyMode).toBe('on');
    });
});
