import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import FirstRunGuide from '@/components/onboarding/FirstRunGuide';
import home from '@/lib/i18n/messages/es/home.json';

// ExperienceModeForm usa useRouter (refresh tras elegir nivel); en el
// test no se elige nada, solo se comprueba el estado inicial.
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh: vi.fn() }),
}));
vi.mock('@/lib/actions/username.actions', () => ({
    updateUsername: vi.fn(),
    checkUsernameAvailability: vi.fn(async () => 'free'),
}));
vi.mock('@/lib/actions/text-size.actions', () => ({
    updateTextSize: vi.fn(async () => ({ ok: true })),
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

    it('mantiene el título, el texto y el enlace de cada paso del diccionario', () => {
        render(<FirstRunGuide />);
        const steps = within(screen.getByText(home.firstRun.routeTitle).nextElementSibling as HTMLElement).getAllByRole('listitem');
        for (const [index, key] of (['follow', 'read', 'alert'] as const).entries()) {
            const copy = home.firstRun.steps[key];
            expect(within(steps[index]).getByText(copy.title)).toBeInTheDocument();
            expect(within(steps[index]).getByText(copy.body)).toBeInTheDocument();
            expect(within(steps[index]).getByRole('link', { name: copy.cta })).toBeInTheDocument();
        }
    });

    it('sin username (cuenta antigua u OAuth) ofrece elegirlo en onboarding; con él, no', () => {
        const { unmount } = render(<FirstRunGuide username={null} />);
        expect(screen.getByTestId('onboarding-username')).toBeInTheDocument();
        expect(screen.getByTestId('username-form')).toBeInTheDocument();
        unmount();
        render(<FirstRunGuide username="ya_tiene" />);
        expect(screen.queryByTestId('onboarding-username')).toBeNull();
    });

    it.each([null, 'ya_tiene'])('nivel primero y salida al panel al final, sin competir arriba (%s)', (username) => {
        render(<FirstRunGuide username={username} />);
        const skip = screen.getByRole('link', { name: home.firstRun.skipCta });
        expect(skip).toHaveAttribute('href', '/inicio?panel=1');
        // La accion principal (elegir nivel) va antes que riesgo y ruta;
        // saltar al panel queda despues de todo.
        const level = screen.getByTestId('experience-mode-form');
        expect(level.compareDocumentPosition(screen.getByText(home.firstRun.riskTitle)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(level.compareDocumentPosition(skip) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(screen.getByText(home.firstRun.routeTitle).compareDocumentPosition(skip) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('ofrece ajustar el tamaño de letra en la primera entrada', () => {
        const { container } = render(<FirstRunGuide username="ya_tiene" />);
        expect(screen.getByTestId('onboarding-text-size')).toBeInTheDocument();
        const options = container.querySelectorAll('[data-testid="text-size-form"] button[aria-pressed]');
        expect(options).toHaveLength(4);
        for (const option of options) expect(option.className).toContain('min-h-12');
    });

    it('la ruta corta enlaza los tres pasos y la salida al panel', () => {
        const { container } = render(<FirstRunGuide />);
        expect(container.querySelector('a[href="/watchlist?anadir=1"]')).not.toBeNull();
        expect(container.querySelector('a[href="/research"]')).not.toBeNull();
        expect(container.querySelector('a[href="/alerts"]')).not.toBeNull();
        expect(container.querySelector('a[href="/inicio?panel=1"]')).not.toBeNull();
    });
});
