/**
 * Gastos y ahorro (Plan): la pestaña vive en /plan?tab=gastos-ahorro sin
 * botón nuevo en la barra móvil, el Sankey lleva tabla equivalente y las
 * actions hablan con el contrato /api/plan/personal-finance.
 *   node --experimental-strip-types --test scripts/plan-personal-finance-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');

describe('gastos y ahorro en Plan', () => {
    it('la pestaña se resuelve por ?tab=gastos-ahorro dentro de /plan', () => {
        const page = read('app/(root)/plan/page.tsx');
        assert.match(page, /gastos-ahorro/);
        assert.match(page, /PersonalFinanceView/);
        // Sin navegación duplicada: la página no monta barra móvil ni menú.
        assert.doesNotMatch(page, /MobileNav|BottomNav|SectionNav/);
    });

    it('las actions usan el contrato personal-finance completo', () => {
        const actions = read('lib/actions/personal-finance.actions.ts');
        assert.match(actions, /\/api\/plan\/personal-finance/);
        assert.match(actions, /method: 'PUT'/);
        assert.match(actions, /method: 'POST'/);
        assert.match(actions, /method: 'PATCH'/);
        assert.match(actions, /method: 'DELETE'/);
        assert.match(actions, /requireAuthenticatedUser/);
    });

    it('Sankey decorativo con tabla equivalente y variante móvil sin scroll', () => {
        const sankey = read('components/plan/PersonalFinanceSankey.tsx');
        assert.match(sankey, /aria-hidden="true"/);
        assert.match(sankey, /<caption/);
        assert.match(sankey, /scope="col"/);
        assert.match(sankey, /sm:hidden/);
        assert.doesNotMatch(sankey, /overflow-x-auto|overflow-x-scroll|min-w-\[/);
    });

    it('una sola viñeta (i) y un solo aviso de falta en la vista', () => {
        const view = read('components/plan/PersonalFinanceView.tsx');
        assert.equal(view.match(/<InfoTip/g)?.length, 1);
        assert.match(view, /summary\.shortfall/);
        assert.doesNotMatch(view, /transition-all/);
    });

    it('i18n es/en con las mismas claves personalFinance', () => {
        const keys = (value: unknown, prefix = ''): string[] =>
            value !== null && typeof value === 'object'
                ? Object.entries(value as Record<string, unknown>)
                    .flatMap(([k, v]) => keys(v, prefix ? `${prefix}.${k}` : k))
                : [prefix];
        const es = JSON.parse(read('lib/i18n/messages/es/plan.json'));
        const en = JSON.parse(read('lib/i18n/messages/en/plan.json'));
        assert.deepEqual(keys(es.personalFinance).sort(), keys(en.personalFinance).sort());
    });
});
