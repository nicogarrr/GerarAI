import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';

const redirect = vi.fn((url: string) => { throw new Error(`REDIRECT:${url}`); });
vi.mock('next/navigation', () => ({ redirect: (url: string) => redirect(url) }));

import PoliticiansRedirect from '@/app/(root)/politicos/page';
import { politiciansHref } from '@/components/insider/PoliticiansListSection';

// /politicos deja de ser página: es la pestaña Políticos de /insider
// (?vista=politicos, junto a Insider) y su ruta solo redirige, con filtros.
describe('políticos dentro de /insider', () => {
  it('/politicos redirige a la sección de /insider conservando los filtros', async () => {
    await expect(PoliticiansRedirect({ searchParams: Promise.resolve({ partido: 'D', orden: 'late', ticker: 'X' }) })).rejects.toThrow('REDIRECT:/insider?partido=D&orden=late&vista=politicos#politicos');
    await expect(PoliticiansRedirect({ searchParams: Promise.resolve({}) })).rejects.toThrow('REDIRECT:/insider?vista=politicos#politicos');
  });

  it('los filtros de la lista enlazan a /insider#politicos, no a una página aparte', () => {
    expect(politiciansHref({ camara: 'all', partido: 'all', orden: 'trades' }, { partido: 'R' })).toBe('/insider?vista=politicos&partido=R#politicos');
    expect(politiciansHref({ camara: 'house', partido: 'all', orden: 'late', q: 'pelosi' }, { pagina: '2' })).toBe('/insider?vista=politicos&camara=house&orden=late&q=pelosi&pagina=2#politicos');
  });

  it('el menú lateral no tiene destino Políticos (vive dentro de /insider)', () => {
    const menu = readFileSync(path.join(process.cwd(), 'lib/constants.ts'), 'utf8');
    expect(menu).not.toContain("href: '/politicos'");
  });
});
