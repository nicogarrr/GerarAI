import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';

import PublicReadingPrefs from '@/components/landing/PublicReadingPrefs';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';

afterEach(() => {
    cleanup();
    document.cookie = 'gerarai_experience_mode=; path=/; max-age=0';
    document.cookie = 'gerarai_text_size=; path=/; max-age=0';
    delete document.documentElement.dataset.textSize;
});

function renderPrefs() {
    return render(
        <ExperienceModeProvider mode="principiante">
            <PublicReadingPrefs initialMode="principiante" initialTextSize="normal" />
        </ExperienceModeProvider>,
    );
}

it('sin cuenta: ofrece Simple/Intermedio/Experto y guarda el nivel en la cookie', () => {
    renderPrefs();
    expect(screen.getByText(/Lee a tu manera, sin cuenta/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Simple' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Experto' }));
    expect(document.cookie).toContain('gerarai_experience_mode=avanzado');
    expect(screen.getByRole('button', { name: 'Experto' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Simple' })).toHaveAttribute('aria-pressed', 'false');
});

it('sin cuenta: la letra grande se aplica al momento y queda en la cookie', () => {
    renderPrefs();
    expect(screen.getByRole('button', { name: 'Normal' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Grande' }));
    expect(document.cookie).toContain('gerarai_text_size=grande');
    expect(document.documentElement.dataset.textSize).toBe('grande');
    expect(screen.getByRole('button', { name: 'Grande' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Muy grande' }));
    expect(document.cookie).toContain('gerarai_text_size=muy-grande');
    expect(document.documentElement.dataset.textSize).toBe('muy-grande');
});
