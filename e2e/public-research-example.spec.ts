import { expect, test } from '@playwright/test';

const enabled = process.env.E2E_UI_RUN === '1';

test.describe('ejemplo público de investigación', () => {
    test.skip(!enabled, 'Set E2E_UI_RUN=1 to run browser tests.');
    test.use({ locale: 'es-ES' });

    for (const width of [320, 360, 1440]) {
        test(`portada a SEC EDGAR por teclado a ${width}px`, async ({ page }) => {
            await page.setViewportSize({ width, height: 900 });
            await page.goto('/');
            const preview = page.getByTestId('landing-research-preview');
            const link = preview.getByRole('link', { name: 'Explorar la ficha de ejemplo' });
            await expect(link).toBeVisible();
            await link.focus();
            await page.keyboard.press('Enter');
            await expect(page).toHaveURL(/\/ejemplo$/);
            await expect(page.getByRole('heading', { name: 'Microsoft Corporation', level: 1 })).toBeVisible();
            const figures = page.locator('[data-demo-figure]');
            await expect(figures).toHaveCount(7);
            await expect(figures.locator('a[href^="https://www.sec.gov/"]')).toHaveCount(7);
            await expect(figures.filter({ hasText: 'Efectivo neto de actividades operativas' })).toHaveCount(1);
            await expect(figures.first()).toContainText('29 de julio de 2026');
            await expect(figures.last()).toContainText('22 de octubre de 2026');
            await expect(page.locator('[data-demo-unavailable]')).toHaveCount(3);
            expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
        });
    }
});
