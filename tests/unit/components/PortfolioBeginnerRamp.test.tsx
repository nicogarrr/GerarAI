import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import PortfolioBeginnerRamp from '@/components/portfolio/PortfolioBeginnerRamp';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import type { ExperienceMode } from '@/lib/ui/experience-mode';

function renderRamp(mode: ExperienceMode) {
    return render(
        <ExperienceModeProvider mode={mode}>
            <PortfolioBeginnerRamp />
        </ExperienceModeProvider>,
    );
}

it('Simple: resumen llano, siguiente paso y guía por nivel', () => {
    renderRamp('principiante');
    expect(screen.getByTestId('portfolio-beginner-ramp')).toHaveTextContent(/En llano/);
    expect(screen.getByText(/Siguiente paso/)).toBeInTheDocument();
    expect(screen.getByText(/Guía por nivel/)).toBeInTheDocument();
});

it('Intermedio: solo el resumen llano breve, sin siguiente paso ni guía', () => {
    renderRamp('intermedio');
    expect(screen.getByTestId('portfolio-beginner-ramp')).toHaveTextContent(/En llano/);
    expect(screen.queryByText(/Siguiente paso/)).toBeNull();
    expect(screen.queryByText(/Guía por nivel/)).toBeNull();
});

it('Experto: sin «En llano»', () => {
    renderRamp('avanzado');
    expect(screen.queryByTestId('portfolio-beginner-ramp')).toBeNull();
    expect(screen.queryByText(/En llano/)).toBeNull();
});
