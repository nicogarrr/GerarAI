import { expect, test } from '@playwright/test';

test.describe('El 404 de una ficha pública no depende de la hidratación', () => {
  test.skip(process.env.E2E_UI_RUN !== '1', 'Necesita frontend E2E');
  test.use({ javaScriptEnabled: false, locale: 'es-ES' });

  for (const [lang, heading] of [['es', 'Página no encontrada'], ['en', 'Page not found']]) {
    test(`ticker no curado, HTTP 404 y contenido visible (${lang})`, async ({ page }) => {
      const response = await page.goto(`/empresa/NOEXISTE123?lang=${lang}`);
      expect(response?.status()).toBe(404);
      await expect(page).toHaveURL(new RegExp(`/empresa/NOEXISTE123\\?lang=${lang}$`));
      await expect(page.getByRole('heading', { name: heading })).toBeVisible();
      expect(await page.getByRole('main').getByRole('link').evaluateAll(links => links.map(link => link.getAttribute('href'))))
        .toEqual([`/?lang=${lang}`, `/metodologia?lang=${lang}`, `/help?lang=${lang}`]);
      await expect(page.locator('meta[name="robots"][content*="noindex"]').first()).toBeAttached();
    });
  }

  test('la ficha conocida sigue siendo un 200 indexable', async ({ page }) => {
    const response = await page.goto('/empresa/MSFT');
    expect(response?.status()).toBe(200);
    await expect(page.getByRole('heading', { name: 'Microsoft Corporation' })).toBeVisible();
  });
});
