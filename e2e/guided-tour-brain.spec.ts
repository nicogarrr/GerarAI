import { expect, test } from '@playwright/test';
import { waitForHydration } from './fixtures/wait-for-hydration';

test.skip(process.env.E2E_UI_RUN !== '1', 'Local UI required');
test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, locale: 'es-ES' });

for (const exit of ['Siguiente', 'Saltar tour', 'Escape'] as const) {
    test(`paso Cerebro: ${exit} sigue disponible y termina la vista previa`, async ({ page }) => {
        const posts: string[] = [];
        await page.route(/\/api\/(?:chat|brain|llm)\b/, route => {
            if (route.request().method() === 'POST') posts.push('unexpected post');
            return route.abort();
        });
        await page.goto('/inicio?tour=1');
        await waitForHydration(page);
        const tour = page.getByRole('dialog', { name: 'Tour guiado de primera vez' });
        const next = tour.getByRole('button', { name: 'Siguiente', exact: true });
        for (const suffix of ['/discover', '/watchlist']) {
            await next.click();
            await expect(page).toHaveURL(new RegExp(suffix + '$'));
        }

        await next.click();
        const brain = page.locator('dialog[aria-labelledby="global-brain-title"][open]');
        await expect(brain).toBeVisible();
        await expect(next).toBeFocused();
        await expect(tour.getByText('Paso 4 de 6')).toBeVisible();
        if (exit === 'Escape') await page.keyboard.press('Escape');
        else await tour.getByRole('button', { name: exit, exact: true }).click({ timeout: 3000 });
        await expect(brain).toHaveCount(0);
        if (exit === 'Siguiente') {
            await expect(page).toHaveURL(/\/portfolio$/);
            await expect(tour.getByText('Paso 5 de 6')).toBeVisible();
        } else {
            await expect(tour).toHaveCount(0);
            await expect(page).toHaveURL(/\/watchlist$/);
        }
        expect(posts).toEqual([]);
    });
}

test('fuera del tour Cerebro mantiene el diálogo modal y el foco de escritura', async ({ page }) => {
    await page.goto('/inicio');
    await waitForHydration(page);
    await page.getByRole('button', { name: 'Abrir el cerebro', exact: true }).first().click();
    const modal = page.locator('dialog[aria-labelledby="global-brain-title"]:modal');
    await expect(modal).toBeVisible();
    await expect(modal.locator('#global-brain-input')).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(modal).toHaveCount(0);
});
