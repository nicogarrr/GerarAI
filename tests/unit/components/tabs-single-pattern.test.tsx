import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// A24-2 P1: un solo patron de pestanas (fila unica, scroll con indicio,
// activa visible). Ningun consumidor vuelve a envolver ni a ocultar el
// indicio de scroll.
const read = (path: string) => readFileSync(path, 'utf8');

describe('A24-2: componente de pestanas unico con indicio', () => {
    it('TabsList impone nowrap + scroll-affordance + flecha + activa visible', () => {
        const src = read('components/ui/tabs.tsx');
        expect(src).toContain('scroll-affordance-x');
        expect(src).toContain('flex-nowrap');
        expect(src).toContain('overflow-x-auto');
        expect(src).toContain('ChevronRight');
        expect(src).toContain('[data-state="active"]');
        // Sin min-w-0 la barra empujaba fuera de su hueco y se cortaba.
        expect(src).toContain('min-w-0 max-w-full');
    });

    it('los consumidores ya no envuelven ni ocultan el scroll', () => {
        for (const path of [
            // Mercado/LiveMarketsPanel: frente aparte de Nicolas 20:23, no duplicar.
            'components/paper-trading/ManualDemoPanel.tsx',
            'components/proPicks/ProPicksTabs.tsx',
            'components/help/HelpTabs.tsx',
            'app/(root)/knowledge/page.tsx',
            'components/portfolio/PortfolioTabs.tsx',
        ]) {
            const src = read(path);
            const list = src.match(/<TabsList[\s\S]*?>/)?.[0] ?? '';
            expect(list, path).not.toContain('flex-wrap');
            expect(list, path).not.toContain('scrollbar-hide');
            expect(list, path).not.toContain('overflow-visible');
            expect(list, path).not.toContain('w-max');
        }
    });
});
