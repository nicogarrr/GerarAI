import { expect, test } from '@playwright/test';

test.describe('cabecera pública: controles dentro del marco y accesibles', () => {
  test.skip(process.env.E2E_UI_RUN !== '1', 'Necesita frontend E2E');

  for (const width of [320, 360, 1280]) {
    test(`controles y navegación a ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto('/');
      await page.evaluate(() => document.fonts.ready);
      const header = page.locator('.public-header-inner');
      await expect(header).toBeVisible();
      const home = header.locator('a[href="/"]');
      const signIn = header.locator('a[href="/sign-in"]');
      const trigger = header.getByRole('button', { name: 'Abrir menú de páginas' });
      const frame = (await header.boundingBox())!;
      const controls = width < 1024 ? [home, signIn, trigger] : [home, signIn];
      for (const control of controls) {
        await expect(control).toBeVisible();
        const target = (await control.boundingBox())!;
        expect(target.width).toBeGreaterThanOrEqual(44);
        expect(target.height).toBeGreaterThanOrEqual(44);
        expect(target.x).toBeGreaterThanOrEqual(frame.x);
        expect(target.x + target.width).toBeLessThanOrEqual(frame.x + frame.width);
      }
      await expect(home).toHaveAccessibleName(/GerarAI/i);
      if (width < 1024) {
        await trigger.click();
        await expect(page.getByRole('dialog')).toBeVisible();
        await page.keyboard.press('Escape');
        await expect(page.getByRole('dialog')).toHaveCount(0);
        await expect(trigger).toBeFocused();
      } else {
        await expect(trigger).toBeHidden();
        await expect(header.getByRole('link', { name: 'Metodología' })).toBeVisible();
      }
    });
  }
});
