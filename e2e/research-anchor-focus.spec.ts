import { expect, test } from '@playwright/test';
import { waitForHydration } from './fixtures/wait-for-hydration';

test.skip(process.env.E2E_UI_RUN !== '1', 'Local UI required');

for (const width of [375, 1280]) {
  test.describe(`foco de lectura de la ficha a ${width}px`, () => {
    test.use({ viewport: { width, height: 812 }, hasTouch: width < 768, isMobile: width < 768 });

    for (const id of ['tesis-actual', 'valoracion']) {
      test(`el enlace a ${id} desplaza la lectura y Tab continúa en la sección`, async ({ page }) => {
        await page.goto('/research/MSFT' + (id === 'valoracion' ? '?view=valoracion' : ''));
        await waitForHydration(page);
        const section = page.locator('section#' + id);
        await expect(section).toHaveCount(1);
        // Hay empresas sin tesis publicada o sin precio justo calculable.
        // En ese caso el índice de la ficha debe seguir llevando a la sección.
        const card = id === 'valoracion' ? 'fair-value-card' : 'thesis-decision-card';
        const cta = page.getByTestId(card).locator('a:visible[href$="#' + id + '"]').first();
        const link = await cta.isVisible() ? cta : page.locator('main nav a[href="#' + id + '"]').first();
        await expect(link).toBeVisible();
        if (width < 768) await link.tap();
        else { await link.focus(); await page.keyboard.press('Enter'); }
        await expect(page).toHaveURL(new RegExp('#' + id + '$'));
        await expect(section).toBeFocused();
        await expect(section.getByRole('heading', { level: 2 }).first()).toBeInViewport();
        await page.keyboard.press('Tab');
        await expect.poll(() => section.evaluate(node => node.contains(document.activeElement))).toBe(true);
      });
    }
  });
}

test('la URL anterior de tesis conserva el recorrido de teclado', async ({ page }) => {
  await page.goto('/research/MSFT?section=tesis-actual');
  await expect(page.locator('section#tesis-actual')).toBeFocused();
  await page.keyboard.press('Tab');
  await expect.poll(() => page.locator('section#tesis-actual').evaluate(node => node.contains(document.activeElement))).toBe(true);
});
