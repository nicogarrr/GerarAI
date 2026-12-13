import { expect, test } from '@playwright/test';

test.skip(process.env.E2E_UI_RUN !== '1', 'Local UI required');

test('en Cripto se puede saltar la navegación con el teclado', async ({ page }) => {
  await page.goto('/cripto');
  const main = page.getByRole('main');
  await expect(main).toHaveCount(1);
  await expect(main.getByRole('heading', { level: 1 })).toBeVisible();
  const skip = page.locator('a.skip-link[href="#content"]');
  await page.keyboard.press('Tab');
  await expect(skip).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(main).toBeFocused();
  await expect(main).toBeInViewport();
});
