import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { BrainSourceSearch } from '@/components/brain/BrainSourceSearch';

const search = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/research-tools.actions', () => ({ searchResearchLibrary: search }));
beforeEach(() => { search.mockReset().mockResolvedValue({ results: [] }); });

describe('Cerebro: búsqueda de fuentes', () => {
    it('does not search on composing Meta+Enter; committed text stays lexical', async () => {
        render(<BrainSourceSearch draft="かぶ" onBack={vi.fn()} />);
        const box = screen.getByRole('textbox', { name: 'Palabras clave' });
        expect(fireEvent.keyDown(box, { key: 'Enter', metaKey: true, isComposing: true })).toBe(true);
        expect(search).not.toHaveBeenCalled();
        expect(box).toHaveValue('かぶ');
        fireEvent.change(box, { target: { value: '株価' } });
        fireEvent.keyDown(box, { key: 'Enter', metaKey: true });
        await waitFor(() => expect(search).toHaveBeenCalledOnce());
        expect(search).toHaveBeenCalledWith({ query: '株価', entityTypes: 'knowledge_chunk', statuses: 'ready', includeVector: false });
    });
});
