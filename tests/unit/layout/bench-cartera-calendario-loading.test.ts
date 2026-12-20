import { existsSync, readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Bench cartera/calendario: /calendar (y subrutas) y /corporate-actions
// caían en el esqueleto genérico de (root), que no espeja ninguna de las dos
// pantallas; las valoraciones de /portfolio viajaban en el bundle inicial y
// leían al hidratar pese a vivir bajo el pliegue.
describe('esqueletos propios de calendario y acciones corporativas', () => {
    it('/calendar tiene loading.tsx completo que espeja cabecera, pestañas y lista', () => {
        const path = 'app/(root)/calendar/loading.tsx';
        expect(existsSync(path)).toBe(true);
        const source = readFileSync(path, 'utf8');
        expect(source).toContain('<LoadingShell');
        expect(source).toContain('<TimedFallback');
        // Mismo ancho que la página real (max-w-4xl), no el genérico 1600px.
        expect(source).toContain('max-w-4xl');
        expect(source).not.toContain('max-w-[1600px]');
    });

    it('/corporate-actions tiene loading.tsx propio a ancho completo', () => {
        const path = 'app/(root)/corporate-actions/loading.tsx';
        expect(existsSync(path)).toBe(true);
        const source = readFileSync(path, 'utf8');
        expect(source).toContain('<LoadingShell');
        expect(source).toContain('<TimedFallback');
        expect(source).toContain('max-w-[1600px]');
    });

    it('el estado de sincronización corporativo sigue pidiéndose solo en el caso vacío', () => {
        // Guard previo (#2969): con eventos visibles no se pide; el arreglo
        // de este frente es el esqueleto, no una lectura extra por visita.
        const source = readFileSync('app/(root)/corporate-actions/page.tsx', 'utf8');
        expect(source).toContain('visibleCount === 0');
        expect(source).toContain('await getCorporateActionsSyncStatus()');
    });

    it('las valoraciones de cartera se cargan lazy al acercarse al viewport', () => {
        const wrapper = readFileSync('components/portfolio/PortfolioValuationSummaryGrid.tsx', 'utf8');
        expect(wrapper).toContain("from '@/components/research/LazyValuationSummaryGrid'");
        const lazy = readFileSync('components/research/LazyValuationSummaryGrid.tsx', 'utf8');
        expect(lazy).toContain("dynamic(\n  () => import('@/components/research/ValuationSummaryGrid')");
        expect(lazy).toContain('ssr: false');
        expect(lazy).toContain('<LazyMount rootMargin="400px"');
        const page = readFileSync('app/(root)/portfolio/page.tsx', 'utf8');
        expect(page).toContain("from '@/components/portfolio/PortfolioValuationSummaryGrid'");
        expect(page).not.toContain("from '@/components/research/ValuationSummaryGrid'");
    });
});
