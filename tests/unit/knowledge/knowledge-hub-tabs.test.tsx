import { render, screen, cleanup } from '@testing-library/react';
import { describe, it, expect, vi, afterEach } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/knowledge' }));

import KnowledgeHubTabs from '@/components/knowledge/KnowledgeHubTabs';

afterEach(cleanup);

describe('KnowledgeHubTabs', () => {
    it('el grafo tiene entrada visible desde el hub de Biblioteca', () => {
        render(<KnowledgeHubTabs />);
        const grafo = screen.getByRole('link', { name: 'Grafo' });
        expect(grafo).toHaveAttribute('href', '/knowledge-graph');
        expect(screen.getByRole('link', { name: 'Biblioteca' })).toHaveAttribute('href', '/knowledge');
    });

    it('no ofrece el antiguo inventario global como una pestaña de Biblioteca', () => {
        render(<KnowledgeHubTabs />);
        const hrefs = screen.getAllByRole('link').map((link) => link.getAttribute('href'));
        expect(hrefs).toEqual(['/knowledge', '/inversores/aprender', '/knowledge-graph']);
    });
});
