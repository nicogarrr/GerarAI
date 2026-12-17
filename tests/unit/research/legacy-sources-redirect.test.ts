import { expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({
    redirect: (path: string): never => { throw new Error(`redirect:${path}`); },
}));
import ResearchSourcesLegacyPage from '@/app/(root)/research/sources/page';

it.each([
    [' brk/b ', '/research/BRK.B?view=fuentes#documentos'],
    [['san.mc', 'MSFT'], '/research/SAN.MC?view=fuentes#documentos'],
    ['..', '/research'], ['.', '/research'], ['MSFT?view=overview', '/research'], [undefined, '/research'],
] as const)('legacy Sources routes %j to %s', async (ticker, path) => {
    const searchParams = Promise.resolve({ ticker: typeof ticker === 'string' || ticker === undefined ? ticker : [...ticker] });
    await expect(ResearchSourcesLegacyPage({ searchParams })).rejects.toThrow(`redirect:${path}`);
});
