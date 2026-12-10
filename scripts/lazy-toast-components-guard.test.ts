import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Rendimiento: sonner (~34 KB min) no pertenece al JS de primera carga. La
// saga lazyToast (#7349, #7373, #7382, #7411, #7437, #7465, #7475, #7477,
// #7486, plan) lo sacó del cierre estático de estos componentes. Un revert
// silencioso de CUALQUIERA de ellos a `import { toast } from 'sonner'`
// recolocaría sonner en el chunk eager de su pantalla y ningún test lo
// pillaría (los tests mockean sonner por la fachada). Este guard pinea la
// lista: cada fichero debe importar la fachada y no a sonner directamente.
const LAZY_TOAST_PINNED: readonly string[] = [
    // shell (#7373)
    'components/UserDropdownMenu.tsx',
    // portfolio (#7411)
    'components/portfolio/AddTransactionDialog.tsx',
    'components/portfolio/CashBalanceDialog.tsx',
    'components/portfolio/EditTransactionDialog.tsx',
    'components/portfolio/ImportIBKRButton.tsx',
    'components/portfolio/ImportImageButton.tsx',
    'components/portfolio/PortfolioHoldings.tsx',
    'components/portfolio/PortfolioTransactions.tsx',
    'components/portfolio/RefreshPortfolioButton.tsx',
    'components/portfolio/SyncDividendsButton.tsx',
    // research (#7437)
    'components/research/DeleteSotpResultButton.tsx',
    'components/research/InferInputsButton.tsx',
    'components/research/QuickAlertPopoverBody.tsx',
    'components/research/ThesisApproveButton.tsx',
    'components/research/WaccRefreshButton.tsx',
    // settings (#7465)
    'components/settings/BaseCurrencyForm.tsx',
    'components/settings/DcaAlertsForm.tsx',
    'components/settings/LlmSettingsForm.tsx',
    'components/settings/TaxDeclarantForm.tsx',
    // watchlist (#7475)
    'components/watchlist/DcaEvaluateButton.tsx',
    'components/watchlist/WatchlistAddDialog.tsx',
    'components/watchlist/WatchlistRemoveButton.tsx',
    // security (#7477)
    'components/security/ChangePassword.tsx',
    'components/security/PrivacySettings.tsx',
    'components/security/TwoFactorSettings.tsx',
    // alerts (#7486)
    'components/alerts/AlertsManager.tsx',
    'components/alerts/DeliveryChannelsPanel.tsx',
    // plan
    'components/plan/PlanContributionDialog.tsx',
    'components/plan/PlanSetupDialog.tsx',
    // forms (#7491)
    'components/forms/FileUploadInput.tsx',
    'components/forms/MutationForm.tsx',
    // sueltos
    'components/calendar/SubscriptionManager.tsx',
    'components/corporate-actions/CorporateActionsView.tsx',
    'components/export/ExportView.tsx',
    'components/knowledge/DeleteKnowledgeButton.tsx',
    'components/pwa/ServiceWorkerRegister.tsx',
    'components/screener/FollowButton.tsx',
    'components/taxes/TaxesView.tsx',
    'components/work-products/WorkProductDialog.tsx',
];

// lib/toast.ts (showErrorToast) también difiere sonner desde #7382.
const LAZY_TOAST_LIBS: readonly string[] = ['lib/toast.ts'];

for (const file of [...LAZY_TOAST_PINNED, ...LAZY_TOAST_LIBS]) {
    test(`${file} usa la fachada lazyToast y no importa sonner directo`, () => {
        const src = readFileSync(file, 'utf8');
        assert.ok(
            !src.includes("from 'sonner'"),
            `${file} volvió a importar sonner directo: sonner reaparece en su chunk de primera carga`,
        );
        assert.ok(
            src.includes("@/lib/lazy-toast"),
            `${file} debe importar la fachada @/lib/lazy-toast`,
        );
    });
}

// El único importador directo de sonner permitido es la propia fachada.
test('la fachada lib/lazy-toast.ts es quien importa sonner (dynamic import)', () => {
    const src = readFileSync('lib/lazy-toast.ts', 'utf8');
    assert.ok(src.includes("import('sonner')"));
});
