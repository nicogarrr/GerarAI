import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BrainExpertTeam } from '@/components/brain/BrainExpertTeam';

describe('Brain expert routing', () => {
    it('distinguishes fallback from the panel for experts who responded', () => {
        const { rerender } = render(<BrainExpertTeam fallback="disabled" />);
        expect(screen.getByText('Equipo desactivado. Respuesta del Cerebro general.')).toBeInTheDocument();
        expect(screen.queryByTestId('brain-expert-team')).not.toBeInTheDocument();
        rerender(<BrainExpertTeam fallback="timeout" />);
        expect(screen.getByText('El equipo no llegó a tiempo. Respuesta del Cerebro general.')).toBeInTheDocument();
        rerender(<BrainExpertTeam experts={['red_team']} />);
        expect(screen.getByTestId('brain-expert-team')).toHaveTextContent('Red team');
        expect(screen.queryByText(/Respuesta del Cerebro general/)).not.toBeInTheDocument();
    });
});
