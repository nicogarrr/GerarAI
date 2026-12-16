import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { PlanFinanceLink, PortfolioMovementsLink } from '@/components/plan/PlanPortfolioCrossLinks';

describe('enlaces contextuales Cartera ↔ Plan/Gastos y ahorro', () => {
    it('Cartera enlaza a la pestaña existente de gastos y ahorro', () => {
        const markup = renderToStaticMarkup(<PlanFinanceLink />);
        expect(markup).toContain('href="/plan?tab=gastos-ahorro"');
        expect(markup).toContain('Ver gastos y ahorro en Plan');
        expect(markup).toContain('min-h-11');
    });

    it('Gastos y ahorro enlaza al historial de movimientos existente', () => {
        const markup = renderToStaticMarkup(<PortfolioMovementsLink />);
        expect(markup).toContain('href="/portfolio?tab=movimientos"');
        expect(markup).toContain('historial de movimientos');
        expect(markup).toContain('min-h-11');
    });
});
