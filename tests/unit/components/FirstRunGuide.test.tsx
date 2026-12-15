import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import FirstRunGuide from '@/components/onboarding/FirstRunGuide';

// ExperienceModeForm usa useRouter (refresh tras elegir nivel); en el
// test no se elige nada, solo se comprueba el estado inicial.
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh: vi.fn() }),
}));

describe('FirstRunGuide (primera entrada del principiante)', () => {
    it('abre con «Empieza aquí» y el resumen en lenguaje llano', () => {
        render(<FirstRunGuide />);
        expect(screen.getByText('Empieza aquí')).not.toBeNull();
        expect(screen.getByRole('heading', { level: 1 }).textContent).toContain('Bienvenido a GerarAI');
        expect(screen.getByText(/No compra ni vende por ti/)).not.toBeNull();
    });

    it('explica riesgo y diversificación antes que cualquier cifra', () => {
        render(<FirstRunGuide />);
        expect(screen.getByText(/puede hacerte perder dinero/)).not.toBeNull();
        expect(screen.getByText(/Diversificar es repartir/)).not.toBeNull();
        expect(screen.getByText(/no una recomendación de compra/)).not.toBeNull();
    });

    it('ofrece elegir nivel SIN ninguna opción preseleccionada', () => {
        const { container } = render(<FirstRunGuide />);
        const options = container.querySelectorAll('[data-testid="experience-mode-form"] button[aria-pressed]');
        expect(options).toHaveLength(3);
        for (const option of options) {
            expect(option.getAttribute('aria-pressed')).toBe('false');
        }
    });

    it('la ruta corta enlaza los tres pasos y la salida al panel', () => {
        const { container } = render(<FirstRunGuide />);
        expect(container.querySelector('a[href="/watchlist?anadir=1"]')).not.toBeNull();
        expect(container.querySelector('a[href="/research"]')).not.toBeNull();
        expect(container.querySelector('a[href="/alerts"]')).not.toBeNull();
        expect(container.querySelector('a[href="/inicio?panel=1"]')).not.toBeNull();
    });
});
