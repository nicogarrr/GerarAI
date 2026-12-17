import { expect, it, vi } from 'vitest';
import { Suspense } from 'react';
import { DeferredResearchSection, ResearchSectionContent, ResearchSectionSkeleton } from '@/components/research/DeferredResearchSection';
it('constructs a real Suspense boundary without invoking or awaiting the builder', async () => {
    const build = vi.fn(async () => <p>data</p>);
    const element = DeferredResearchSection({ build });
    expect(element.type).toBe(Suspense);
    expect(build).not.toHaveBeenCalled();
    expect(element.props.children.type).toBe(ResearchSectionContent);
    // La reserva es de sección, nunca el esqueleto de cotización de
    // cabecera (precio/variación/gráfico falsos en cada bloque).
    expect(element.props.fallback.type).toBe(ResearchSectionSkeleton);
    expect(await ResearchSectionContent({ build })).toEqual(<p>data</p>);
});
it('optional error retains inline warning; primary error reaches the route boundary', async () => {
    const error = new Error('offline');
    const build = vi.fn(async () => { throw error; });
    const onError = vi.fn((_error: unknown) => <p>retry</p>);
    expect(await ResearchSectionContent({ build, onError })).toEqual(<p>retry</p>);
    expect(onError).toHaveBeenCalledWith(error);
    await expect(ResearchSectionContent({ build })).rejects.toBe(error);
});

it('un bloque colgado vence al plazo y degrada a onError, no esqueleto eterno', async () => {
    const build = vi.fn(() => new Promise<never>(() => {}));
    const onError = vi.fn((_error: unknown) => <p>retry</p>);
    expect(await ResearchSectionContent({ build, onError, deadlineMs: 5 })).toEqual(<p>retry</p>);
    expect(onError.mock.calls[0][0]).toBeInstanceOf(Error);
    await expect(ResearchSectionContent({ build, deadlineMs: 5 })).rejects.toThrow('section-deadline');
});
