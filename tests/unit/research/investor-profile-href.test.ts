import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const sharedHelper = '@/lib/research/investor-profile-href';

describe('investorProfileHref', () => {
  it.each(['app/(root)/comunidad/page.tsx', 'components/research/CommunityTheses.tsx', 'components/research/SharedListsPanel.tsx', 'components/research/InvestorProfilePanel.tsx'])('%s usa el helper compartido', (path) => {
    expect(readFileSync(path, 'utf8')).toContain(`import { investorProfileHref } from '${sharedHelper}';`);
  });

  it('codifica el nombre en un solo segmento de ruta', async () => {
    const modules = import.meta.glob<{ investorProfileHref: (name: string) => string }>('/lib/research/investor-profile-href.ts');
    const load = modules['/lib/research/investor-profile-href.ts'];
    expect(load).toBeDefined();
    const { investorProfileHref } = await load!();
    expect(investorProfileHref('ñ /?#@')).toBe('/comunidad/inversor/%C3%B1%20%2F%3F%23%40');
  });
});
