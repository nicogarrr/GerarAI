import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import MetodologiaToc from '@/components/landing/MetodologiaToc';

const items = [
    { href: '#capas', label: 'Capas' },
    { href: '#fuentes', label: 'Fuentes' },
    { href: '#anexo', label: 'Anexo' },
];

describe('MetodologiaToc', () => {
    it('el selector móvil empieza plegado y lista las anclas al abrir', () => {
        render(<MetodologiaToc items={items} mobileLabel="Ir a una sección" ariaLabel="Índice" />);
        const trigger = screen.getByRole('button', { name: 'Ir a una sección' });
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
        expect(screen.queryByRole('list')).not.toBeInTheDocument();
        fireEvent.click(trigger);
        expect(trigger).toHaveAttribute('aria-expanded', 'true');
        expect(screen.getByRole('list').querySelector('a[href="#capas"]')).toBeVisible();
    });

    it('pulsar una ancla repliega el selector', () => {
        render(<MetodologiaToc items={items} mobileLabel="Ir a una sección" ariaLabel="Índice" />);
        const trigger = screen.getByRole('button', { name: 'Ir a una sección' });
        fireEvent.click(trigger);
        fireEvent.click(screen.getByRole('list').querySelector('a[href="#fuentes"]')!);
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
    });

    it('Escape repliega el selector y devuelve el foco al botón', () => {
        render(<MetodologiaToc items={items} mobileLabel="Ir a una sección" ariaLabel="Índice" />);
        const trigger = screen.getByRole('button', { name: 'Ir a una sección' });
        fireEvent.click(trigger);
        const link = screen.getByRole('list').querySelector<HTMLAnchorElement>('a[href="#fuentes"]')!;
        link.focus();
        fireEvent.keyDown(link, { key: 'Escape' });
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
        expect(trigger).toHaveFocus();
    });

    it('la fila de pastillas de sm+ sigue presente con las mismas anclas', () => {
        const { container } = render(<MetodologiaToc items={items} mobileLabel="Ir a una sección" ariaLabel="Índice" />);
        // Dos representaciones (móvil y sm+), mismas anclas: 2 enlaces por sección.
        expect(container.querySelectorAll('a[href="#anexo"]')).toHaveLength(2);
    });
});
