import { expect, test } from '@playwright/test';

test.describe('Precios desactivado: 404 dentro del marco público', () => {
  test.skip(process.env.E2E_UI_RUN !== '1', 'Necesita frontend E2E');
  test.skip(process.env.PRICING_PAGE_ENABLED?.trim() === '1', 'Necesita el flag de precios desactivado');
  test.use({ locale: 'es-ES' });

  for (const width of [360, 1440]) {
    test(`una cabecera pública y ningún plan a ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.goto('/precios');
      // Next puede haber iniciado el streaming con HTTP 200: en este test
      // se comprueba el resultado renderizado, no el status de transporte.
      await expect(page.getByRole('heading', { name: 'Página no encontrada' })).toBeVisible();
      await expect(page.locator('header.public-header')).toBeVisible();
      await expect(page.locator('header:visible')).toHaveCount(1);
      await expect(page.getByRole('main')).toHaveCount(1);
      await expect(page.getByRole('main').getByRole('link', { name: 'Volver al inicio' })).toHaveAttribute('href', '/');
      await expect(page.locator('main form')).toHaveCount(0);
      await expect(page.locator('meta[name="robots"][content*="noindex"]').first()).toBeAttached();
    });
  }
});
