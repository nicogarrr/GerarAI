// Pine del diferido de los diálogos de /plan: PlanView y SavingsProjection no
// pueden importar los diálogos de forma estática (eso metería el stack
// radix-dialog + TickerSearchInput en el chunk eager). Los gatillos son
// PlanSetupButton/PlanContributionButton, que cargan el chunk con next/dynamic
// y precargan en hover/focus.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';

const view = readFileSync('components/plan/PlanView.tsx', 'utf8');
const savings = readFileSync('components/portfolio/SavingsProjection.tsx', 'utf8');
const setupButton = readFileSync('components/plan/PlanSetupButton.tsx', 'utf8');
const contributionButton = readFileSync('components/plan/PlanContributionButton.tsx', 'utf8');
const setupDialog = readFileSync('components/plan/PlanSetupDialog.tsx', 'utf8');
const contributionDialog = readFileSync('components/plan/PlanContributionDialog.tsx', 'utf8');

const STATIC_DIALOG_IMPORT = new RegExp("^import\\s+(?:\\w+\\s+from\\s+)?['\"]@/components/plan/Plan(?:Setup|Contribution)Dialog['\"]", 'm');

describe('diálogos de /plan diferidos', () => {
    it('PlanView no importa los diálogos de forma estática', () => {
        assert.doesNotMatch(view, STATIC_DIALOG_IMPORT);
        assert.ok(view.includes("import PlanSetupButton from '@/components/plan/PlanSetupButton'"));
        assert.ok(view.includes("import PlanContributionButton from '@/components/plan/PlanContributionButton'"));
    });
    it('SavingsProjection no importa el diálogo de alta de forma estática', () => {
        assert.doesNotMatch(savings, STATIC_DIALOG_IMPORT);
        assert.ok(savings.includes("import PlanSetupButton from '@/components/plan/PlanSetupButton'"));
    });
    it('los botones cargan el diálogo con next/dynamic y precargan en hover/focus', () => {
        for (const [name, src, loader] of [
            ['PlanSetupButton', setupButton, 'loadPlanSetupDialog'],
            ['PlanContributionButton', contributionButton, 'loadPlanContributionDialog'],
        ] as const) {
            assert.ok(src.includes("from 'next/dynamic'"), name + ' usa next/dynamic');
            assert.ok(src.includes('dynamic('), name + ' envuelve el diálogo en dynamic()');
            assert.ok(src.includes('onPointerEnter={() => void ' + loader + '()}'), name + ' precarga en hover');
            assert.ok(src.includes('onFocus={() => void ' + loader + '()}'), name + ' precarga en foco');
            assert.ok(src.includes('initiallyOpen />'), name + ' monta el diálogo ya abierto tras el clic');
        }
    });
    it('los diálogos aceptan abrirse al montarse (initiallyOpen)', () => {
        for (const [name, src] of [['PlanSetupDialog', setupDialog], ['PlanContributionDialog', contributionDialog]] as const) {
            assert.ok(src.includes('initiallyOpen?: boolean'), name + ' declara la prop');
            assert.ok(src.includes('useState(initiallyOpen)'), name + ' arranca abierto con la prop');
        }
    });
});
